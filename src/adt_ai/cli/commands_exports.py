from __future__ import annotations

import argparse
import time
from functools import partial

from adt_ai.cli import json_findings_database
from adt_ai.cli.commands_export_apex import ApexRun, run_apex_export, run_apex_reveal
from adt_ai.cli.commands_export_db_groups import run_groups_move
from adt_ai.cli.constants import (
    APEX_EXPORT_ACTIONS,
    ConsoleExportDbReporter,
    ExportDbRequest,
    ExportDbRunner,
    GatewayFactory,
    QueryGateway,
    print_module_banner,
)
from adt_ai.cli.context import (
    _apex_actions,
    _apex_explicit_actions,
    _apex_recent_report_only,
    _apex_scope,
    _flatten_arg_groups,
    _load_startup_context,
    _parse_apex_app_selection,
    _parse_apex_export_filter_groups,
    _print_connection_block,
    _print_startup_debug,
)
from adt_ai.cli.context_errors import _is_database_connection_error
from adt_ai.cli.export_apex_owners import (
    apex_lookup_schema,
    resolve_apex_owner_routes,
)
from adt_ai.cli.export_db_baseline import (
    measured_hashes,
    measured_tables,
    narrowing_flags,
    read_measured_identity,
    refusal,
    write_measured_baseline,
)
from adt_ai.cli.export_db_dependencies import refresh_exported_dependencies
from adt_ai.cli.export_git_sync import sync_git_metadata_before_export
from adt_ai.cli.gateways import build_gateway, cached_schema_gateway_factory
from adt_ai.cli.schema_sections import run_schema_sections
from adt_ai.export_db.config import (
    AuthorFilterError,
    ObjectTypeFilterError,
    delete_refusal,
    delete_window_flags,
    resolve_author_filter,
    unexportable_object_types_message,
    unexported_requested_types,
)
from adt_ai.export_db.failures import ExportObjectsFailedError
from adt_ai.export_db.files import ObjectWritePlan
from adt_ai.export_db.groups import resolve_group_inputs
from adt_ai.shared import identity
from adt_ai.shared.backup import apex_backup_config
from adt_ai.shared.error_screen import exit_code_for, print_adt_error
from adt_ai.shared.object_types import normalize_object_type_patterns


def _run_export_db(args: argparse.Namespace, gateway_factory: GatewayFactory | None = None) -> int:
    handler_started_at = time.monotonic()
    print_module_banner("EXPORT_DB")
    measuring = args.baseline is not None
    if measuring:
        refused = narrowing_flags(args)
        if refused:
            # Refused BY NAME and decided from the arguments alone, before any
            # config or connection is read, so the refusal cannot fail for a
            # second reason. A narrowed run would record a PARTIAL baseline that
            # reads on disk exactly like a complete one, and `patch -hash` would
            # then treat every object it never looked at as absent from the
            # target (`#452`).
            print_adt_error("ARGUMENT INVALID", refusal(refused))
            return exit_code_for("ARGUMENT INVALID")
    # Same shape and moment as the baseline refusal: from the arguments alone,
    # before a file is touched. A window or an author names no files (ADT #993).
    windowed = delete_window_flags(
        delete=bool(args.delete), recent=args.recent, by=args.by, my=bool(args.my)
    )
    if windowed:
        print_adt_error("ARGUMENT INVALID", delete_refusal(windowed))
        return exit_code_for("ARGUMENT INVALID")
    startup = _load_startup_context(args)
    root = startup.root
    config = startup.config
    connections = startup.connections
    environment = args.env or connections.default_environment
    schemas = (
        connections.expand_schemas(_flatten_arg_groups(args.schema), environment=environment)
        if args.schema
        else connections.default_schemas(environment)
    )
    schema_connections = {
        schema: connections.resolve(environment=environment, schema=schema)
        for schema in schemas
    }
    schema_export = {
        schema: schema_connections[schema].export
        for schema in schemas
    }
    if args.groups is not None:
        # -groups is a MOVE action: reorganize already-exported files into
        # <object_type>/<group>/ subfolders. It never connects or exports.
        if args.debug:
            _print_startup_debug(startup)
        return run_groups_move(args, root, config, schemas)
    if args.force:
        # -force applies a -groups plan and means nothing on an export. Accepting
        # it here would be the accepted-but-unused flag §Command surface bans.
        print_adt_error(
            "ARGUMENT INVALID",
            "-force APPLIES A -groups PLAN",
            "1) add -groups\n2) or drop -force to export",
        )
        return exit_code_for("ARGUMENT INVALID")
    # `auto_sync_git` (ADT #938): keeps the root `.gitattributes` block current
    # and already-tracked CRLF sources on disk in LF before anything below
    # writes a file. Silent unless something actually changed; never staged.
    # Past the `-groups`/`-force` early returns, so a move or a refusal never
    # touches it.
    sync_git_metadata_before_export(root, config, project_config=startup.project_config)
    # -type resolves onto Oracle's vocabulary at the edge, as recompile does. -name is
    # an identifier pattern: its underscores are real wildcards, so it is left alone.
    flattened_types = _flatten_arg_groups(args.type)
    object_types = (
        normalize_object_type_patterns(flattened_types) if flattened_types else flattened_types
    )
    # A type the config gives no destination used to reach discovery, the
    # overview and then a stack trace, either the file resolver having nowhere to
    # put it or DBMS_METADATA refusing the type outright (`#739`). Refused here
    # because the config alone settles it, so the run never opens a connection
    # for a filter nothing could satisfy.
    unexported = unexported_requested_types(object_types, config)
    if unexported:
        print_adt_error("ARGUMENT INVALID", unexportable_object_types_message(unexported))
        return exit_code_for("ARGUMENT INVALID")
    object_names = _flatten_arg_groups(args.name)
    if args.debug:
        _print_startup_debug(startup)
    def default_gateway_factory(schema: str) -> QueryGateway:
        return build_gateway(startup, schema_connections[schema])

    # Per-schema cache and `-debug` wrap in one shared helper, so the console
    # guard keeps the nesting `build_gateway` documents (`#670`).
    cached_gateway_factory = cached_schema_gateway_factory(
        gateway_factory or default_gateway_factory, debug=args.debug
    )

    group_rules = resolve_group_inputs(startup.config_search_paths)

    try:
        changed_by, my_changes, authors = resolve_author_filter(
            args.by, args.my, config, startup.config_search_paths
        )
    except AuthorFilterError as error:
        print_adt_error("ARGUMENT INVALID", str(error))
        return exit_code_for("ARGUMENT INVALID")

    runner = ExportDbRunner(cached_gateway_factory, fatal_error=_is_database_connection_error)
    measured: dict[str, str] = {}
    # Each table as the export renders it, stored beside the log (ADT #857).
    measured_bodies: dict[str, str] = {}
    # Schemas worked through to the end, refused objects included (`#917`).
    completed: list[str] = []

    # The database a measured run read, for the baseline's header (ADT #1142).
    identities: list[object] = []

    def run_one(schema: str) -> int:
        _print_connection_block(
            cached_gateway_factory(schema), schema_connections[schema], debug=args.debug,
            before_versions = (
                partial(read_measured_identity, identities, cached_gateway_factory, schema)
                if measuring else None
            ),
        )
        failed: ExportObjectsFailedError | None = None
        try:
            plans = run_request(schema)
        except ExportObjectsFailedError as error:
            # Everything else in the schema is written (`#917`), and the refused
            # objects are already listed under their warning. The follow-up
            # below still runs on the written files, the run exits 1, and the
            # next schema still runs.
            failed = error
            plans = error.plans
        # Beside the warning the runner already printed, never instead of it;
        # a measured run's plans are all `hashed` (ADT #1070).
        json_findings_database.export_db_plans(schema, plans, failed)
        if measuring:
            measured.update(measured_hashes(plans, root))
            measured_bodies.update(measured_tables(plans, root, config))
        else:
            # A measured run writes nothing, so it has exported nothing to
            # bring the mirror level with (`#30`).
            refresh_exported_dependencies(
                root, config, schema, plans, cached_gateway_factory, silent=args.silent
            )
        completed.append(schema)
        return 1 if failed is not None else 0

    def run_request(schema: str) -> list[ObjectWritePlan]:
        return runner.run(
            ExportDbRequest(
                root          = root,
                schemas       = [schema],
                config        = config,
                schema_export = {schema: schema_export[schema]},
                object_types  = object_types,
                names         = object_names,
                recent        = args.recent,
                environment   = environment,
                clean         = args.delete,
                reporter      = ConsoleExportDbReporter(
                    silent  = args.silent,
                    compact = args.compact,
                    debug   = args.debug,
                ),
                group_rules   = group_rules,
                changed_by    = changed_by,
                my_changes    = my_changes,
                authors       = authors,
                baseline      = measuring,
                backup        = args.backup,
            )
        )

    try:
        exit_code = run_schema_sections(schemas, run_one, first_started_at=handler_started_at)
    except ObjectTypeFilterError as error:
        # The wildcard route the check above cannot see, raised by the runner
        # once discovery said what is actually in the schema. Same refusal, same
        # exit code, and the shared teardown still prints the TIMER footer.
        print_adt_error("ARGUMENT INVALID", str(error))
        return exit_code_for("ARGUMENT INVALID")
    # A refused object still lets the baseline land (`#917`); a schema that
    # raised before its end never reaches `completed`.
    if measuring and len(completed) == len(schemas):
        write_measured_baseline(
            root, config, environment, schemas, measured,
            override = args.baseline,
            tables   = measured_bodies,
            identities = identities,
        )
    return exit_code


def _run_export_apex(
    args: argparse.Namespace, gateway_factory: GatewayFactory | None = None
) -> int:
    handler_started_at = time.monotonic()
    print_module_banner("EXPORT_APEX")
    startup = _load_startup_context(args)
    root = startup.root
    config = apex_backup_config(startup.config) if args.backup else startup.config
    connections = startup.connections
    environment = args.env or connections.default_environment
    # `-reveal 430 431` names applications exactly as `-app 430 431 -reveal`
    # does (`#858`), so the ids join `-app` once and nothing below reads two
    # sources. A bare `-reveal` is `[]`, which is why every mode test below is
    # `is not None` rather than truthiness.
    reveal = args.reveal is not None
    if args.reveal:
        args.app = [*(args.app or []), args.reveal]
    if not reveal:
        # `auto_sync_git` (ADT #938): same pre-write hook `_run_export_db` runs.
        # `-reveal` only lists applications and writes nothing, so it never syncs.
        sync_git_metadata_before_export(root, config, project_config=startup.project_config)
    try:
        app_selection = _parse_apex_app_selection(_flatten_arg_groups(args.app))
        page_selection, component_filters = _parse_apex_export_filter_groups(
            args.page, args.component
        )
        if args.deep and page_selection is None:
            raise ValueError("-deep REQUIRES -page")
    except ValueError as exc:
        print_adt_error("ARGUMENT INVALID", str(exc))
        return exit_code_for("ARGUMENT INVALID")
    has_app_ranges = bool(app_selection and app_selection.has_ranges)
    sql_app_ids = None if has_app_ranges else _flatten_arg_groups(args.app)
    schema_app_ids: dict[str, list[str]] = {}
    if args.schema:
        schemas = connections.expand_schemas(
            _flatten_arg_groups(args.schema), environment=environment
        )
        connection_schema = schemas[0]
    elif reveal:
        schemas = connections.schema_names(environment)
        connection_schema = apex_lookup_schema(connections, environment, schemas)
    else:
        owner_routes = resolve_apex_owner_routes(
            root, connections, environment, sql_app_ids, kind="apex"
        )
        default_schema = owner_routes.default_schemas[0]
        schemas = list(owner_routes.default_schemas)
        connection_schema = default_schema
        if owner_routes.routes:
            schemas = list(owner_routes.routes)
            schema_app_ids.update(owner_routes.routes)
            if owner_routes.unrouted:
                schemas.append(default_schema)
                schema_app_ids[default_schema] = owner_routes.unrouted
                connection_schema = default_schema
            else:
                connection_schema = schemas[0]
    schema_connections = {
        schema: connections.resolve(environment=environment, schema=schema, kind="apex")
        for schema in schemas
    }
    schema_scope = {
        schema: _apex_scope(
            schema_connections[schema].apex,
            workspace = args.ws,
            group     = args.group,
            app_ids   = schema_app_ids.get(schema, sql_app_ids),
        )
        for schema in schemas
    }
    actions = _apex_actions(args, config)
    explicit_actions = _apex_explicit_actions(args)
    recent_days = args.recent
    recent_report_only = _apex_recent_report_only(args, actions, recent_days)
    # `IDENTITY.yaml` first, git as the fallback (ADT #469). `apex_account` is the
    # name half here rather than `git config user.name`, and it is the key that
    # makes this work at all on a workspace whose developer logins are
    # `FIRST.LAST` rather than addresses; it had been documented and unread since
    # the file was introduced.
    my_name, my_email = (
        identity.resolve_commit_identity(startup.config_search_paths, root)
        if args.my
        else (None, None)
    )
    if args.debug:
        _print_startup_debug(startup)
    if not reveal and not any(actions.values()) and not recent_report_only:
        _print_missing_apex_format_guidance()
        return 2

    def default_gateway_factory(schema: str) -> QueryGateway:
        return build_gateway(startup, schema_connections[schema], project_root=root)

    # Per-schema cache and `-debug` wrap in one shared helper, so the console
    # guard keeps the nesting `build_gateway` documents (`#670`).
    schema_gateway = cached_schema_gateway_factory(
        gateway_factory or default_gateway_factory, debug=args.debug
    )

    def export_apex_gateway_factory(schema: str) -> QueryGateway:
        # `-reveal` is one cross-schema screen read over one connection, so every
        # schema it lists resolves to the same gateway.
        return schema_gateway(connection_schema if reveal else schema)

    # Everything above resolved ONE set of inputs; the two things this command
    # does with them share nothing else, so each is its own function and the
    # `-reveal` early return that used to sit here is the seam (`#670`).
    run = ApexRun(
        args               = args,
        root               = root,
        config             = config,
        connections        = connections,
        environment        = environment,
        schemas            = schemas,
        schema_connections = schema_connections,
        schema_scope       = schema_scope,
        gateway_factory    = export_apex_gateway_factory,
        connection_schema  = connection_schema,
        app_selection      = app_selection,
        actions            = actions,
        explicit_actions   = explicit_actions,
        recent_days        = recent_days,
        recent_report_only = recent_report_only,
        page_selection     = page_selection,
        component_filters  = component_filters,
        my_name            = my_name,
        my_email           = my_email,
        started_at         = handler_started_at,
        # The one factory that opens each schema's OWN connection, which the
        # reveal's id search walks one schema at a time (`#858`).
        schema_gateway_factory = schema_gateway,
    )
    return run_apex_reveal(run) if reveal else run_apex_export(run)


def _print_missing_apex_format_guidance() -> None:
    formats = ", ".join(["-all", *(f"-{action}" for action in APEX_EXPORT_ACTIONS)])
    print("  1) -reveal  list workspaces and applications without exporting")
    print(f"  2) -app N -<format>  export them, formats: {formats}")
    print()
    print("  Example: adtai export_apex -app 1000 -readable")
    print()


__all__ = [name for name in globals() if not name.startswith("__")]
