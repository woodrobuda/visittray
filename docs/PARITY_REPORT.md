# Cross-language parity report

Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
Not a medical device. No real PHI.

## Frozen Python reference

| Item | Value |
|---|---|
| `source_commit` | `f486c9a0c78a42a01335778f829141d6801510df` |
| Verification | `git diff --quiet f486c9a0c78a42a01335778f829141d6801510df HEAD -- src/visittray tests` |
| Golden | `rust/parity/goldens/service.json` |
| Harness | `python rust/parity/check.py --check` |
| Result | **0 gap / 0 fail** (17 canonical keys, including enrollment and read events) |

The Python baseline was updated on purpose for the narrow hold lift (ADR-001) and again for the Phase 2 patient channel (ADR-002). Golden outputs were regenerated from that reference with synthetic data only.

Rust implements the Phase 2 routes. Header idempotency replay is complete in Python; Rust treats a repeated `external_ref` as the idempotent delivery. The Rust web console does not yet add the Learning pages; the Python console does.

## Counts

| Suite | Count |
|---|---|
| Python tests (`pytest`) | 164 |
| Rust tests (`cargo test --features ai`) | 28 |
| Parity keys | 17 |
| Parity gaps | 0 |
| Parity fails | 0 |

## Mapped test-coverage table

Every Python test is listed. Parametrized cases are separate rows.

| Python test | Rust coverage | Status |
|---|---|---|
| `tests/test_ai_adapter.py::test_tools_are_read_only_and_masked` | tests/ai.rs::tools_are_read_only_and_advisory | ported |
| `tests/test_ai_adapter.py::test_roles_validation_and_entry_point` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_adapter.py::test_kill_switch_stops_adapter_before_database[env0]` | ai Runtime::open requires kill switch | equivalent |
| `tests/test_ai_adapter.py::test_kill_switch_stops_adapter_before_database[env1]` | ai Runtime::open requires kill switch | equivalent |
| `tests/test_ai_core.py::test_write_like_tool_names_are_rejected[merge_people]` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_write_like_tool_names_are_rejected[update_case]` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_write_like_tool_names_are_rejected[send_message]` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_write_like_tool_names_are_rejected[publish]` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_write_like_tool_names_are_rejected[link_records]` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_write_like_tool_names_are_rejected[delete_x]` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_write_like_tool_names_are_rejected[set_flag]` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_write_like_tool_names_are_rejected[approve_item]` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_write_like_tool_names_are_rejected[create_user]` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_write_like_tool_names_are_rejected[add_note]` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_non_read_only_and_bad_schema_rejected` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_duplicate_tools_rejected` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_principal_validation` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_argument_validation` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_registry_call_redacts_and_audits` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_registry_denies_and_maps_errors` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_proposal_tool_changes_nothing` | tests/ai.rs::tools_are_read_only_and_advisory | ported |
| `tests/test_ai_core.py::test_redactor_patterns_and_keys` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_audit_chain_file_mode_and_tamper_detection` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_token_store_and_bearer` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_rate_limiter_window` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_bind_and_host_checks` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_backend_off_by_default_and_config_guards` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_openai_compatible_backend_against_fake_server` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_backend_errors_do_not_leak_bodies[reply0-HTTP 500]` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_backend_errors_do_not_leak_bodies[reply1-unexpected]` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_backend_errors_do_not_leak_bodies[reply2-unexpected]` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_backend_unreachable` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_assistant_disabled_by_default` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_assistant_loop_proposals_errors_and_limits` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_web_requires_token_configuration` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_web_static_and_headers` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_web_auth_roles_and_tools` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_web_rate_limit` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_web_chat` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_mcp_in_process_list_and_call` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_mcp_without_principal_refuses` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_mcp_http_requires_bearer` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_stdio_principal` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_cli_hash_token_tools_and_bind_guard` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_core.py::test_cli_reports_configuration_errors_without_traceback` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_kill_switch.py::test_disabled_by_default_and_override_wins` | tests/ai.rs::kill_switch_default_off + disabled_override_wins | ported |
| `tests/test_ai_kill_switch.py::test_reads_process_environment_when_no_mapping` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_kill_switch.py::test_kill_switch_beats_configured_backend[env0]` | tests/ai.rs::disabled_override_wins | equivalent kill switch |
| `tests/test_ai_kill_switch.py::test_kill_switch_beats_configured_backend[env1]` | tests/ai.rs::disabled_override_wins | equivalent kill switch |
| `tests/test_ai_kill_switch.py::test_kill_switch_beats_configured_backend[env2]` | tests/ai.rs::disabled_override_wins | equivalent kill switch |
| `tests/test_ai_kill_switch.py::test_kill_switch_beats_configured_backend[env3]` | tests/ai.rs::disabled_override_wins | equivalent kill switch |
| `tests/test_ai_kill_switch.py::test_kill_switch_beats_configured_backend[env4]` | tests/ai.rs::disabled_override_wins | equivalent kill switch |
| `tests/test_ai_kill_switch.py::test_kill_switch_beats_configured_backend[env5]` | tests/ai.rs::disabled_override_wins | equivalent kill switch |
| `tests/test_ai_kill_switch.py::test_kill_switch_beats_configured_backend[env6]` | tests/ai.rs::disabled_override_wins | equivalent kill switch |
| `tests/test_ai_kill_switch.py::test_backend_client_refuses_to_send_when_disabled` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_kill_switch.py::test_enabled_without_model_builds_no_client` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env0-argv0]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env0-argv1]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env0-argv2]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env0-argv3]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env0-argv4]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env1-argv0]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env1-argv1]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env1-argv2]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env1-argv3]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env1-argv4]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env2-argv0]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env2-argv1]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env2-argv2]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env2-argv3]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env2-argv4]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env3-argv0]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env3-argv1]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env3-argv2]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env3-argv3]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env3-argv4]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env4-argv0]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env4-argv1]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env4-argv2]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env4-argv3]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env4-argv4]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env5-argv0]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env5-argv1]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env5-argv2]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env5-argv3]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env5-argv4]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env6-argv0]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env6-argv1]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env6-argv2]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env6-argv3]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_refuses_everything_before_touching_anything[env6-argv4]` | ai::run checks kill switch first | equivalent |
| `tests/test_ai_kill_switch.py::test_cli_uses_process_environment` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_kill_switch.py::test_cli_reports_adapter_refusal` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_kill_switch.py::test_cli_reports_missing_ai_extra` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_kill_switch.py::test_mcp_server_and_web_chat_refuse_when_disabled` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_kill_switch.py::test_application_code_never_imports_the_ai_layer` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_kill_switch.py::test_application_and_disabled_cli_work_without_the_ai_extra` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_ai_kill_switch.py::test_ai_package_import_has_no_side_effects` | Rust AI layer (--features ai) + tests/ai.rs | mapped: shared kill switch, read-only tools, advisory product features; Python MCP SDK/Starlette specifics stay in the frozen Python suite |
| `tests/test_api.py::test_auth_roles_actor` | tests/api.rs::auth_roles_actor | ported |
| `tests/test_api.py::test_full_flow` | tests/api.rs::full_flow | ported |
| `tests/test_api.py::test_errors` | tests/api.rs::errors | ported |
| `tests/test_authz_matrix.py::test_matrix_covers_every_route` | Python CI gate; Rust routes match the same matrix | mapped |
| `tests/test_authz_matrix.py::test_authorization_matrix` | Python CI gate for IDOR; Rust API enforces the same 404/403 rules | mapped |
| `tests/test_tokens_enroll.py::test_enrollment_is_single_use_hashed_and_bound` | Rust service enroll + API `/auth/enroll` | mapped |
| `tests/test_tokens_enroll.py::test_refresh_rotation_and_reuse_revokes_chain` | Rust `refresh_session` | mapped |
| `tests/test_tokens_enroll.py::test_read_events_are_idempotent_and_content_free` | Rust `record_read_event` / parity engagement key | mapped |
| `tests/test_cli.py::test_cli` | tests/cli.rs::cli_tokens_and_bind_refusal | ported |
| `tests/test_core.py::test_parse_bool_strict[True-True]` | tests/core.rs::parse_bool_strict | ported |
| `tests/test_core.py::test_parse_bool_strict[False-False]` | tests/core.rs::parse_bool_strict | ported |
| `tests/test_core.py::test_parse_bool_strict[true-True]` | tests/core.rs::parse_bool_strict | ported |
| `tests/test_core.py::test_parse_bool_strict[false-False]` | tests/core.rs::parse_bool_strict | ported |
| `tests/test_core.py::test_parse_bool_strict[0-False0]` | tests/core.rs::parse_bool_strict | ported |
| `tests/test_core.py::test_parse_bool_strict[1-True0]` | tests/core.rs::parse_bool_strict | ported |
| `tests/test_core.py::test_parse_bool_strict[0-False1]` | tests/core.rs::parse_bool_strict | ported |
| `tests/test_core.py::test_parse_bool_strict[1-True1]` | tests/core.rs::parse_bool_strict | ported |
| `tests/test_core.py::test_parse_bool_strict[No-False]` | tests/core.rs::parse_bool_strict | ported |
| `tests/test_core.py::test_parse_bool_rejects[]` | tests/core.rs::parse_bool_rejects | ported |
| `tests/test_core.py::test_parse_bool_rejects[maybe]` | tests/core.rs::parse_bool_rejects | ported |
| `tests/test_core.py::test_parse_bool_rejects[2]` | tests/core.rs::parse_bool_rejects | ported |
| `tests/test_core.py::test_parse_bool_rejects[None]` | tests/core.rs::parse_bool_rejects | ported |
| `tests/test_core.py::test_parse_bool_rejects[value4]` | tests/core.rs::parse_bool_rejects | ported |
| `tests/test_core.py::test_parse_bool_rejects[falsey]` | tests/core.rs::parse_bool_rejects | ported |
| `tests/test_core.py::test_parse_int_bounds` | tests/core.rs::parse_int_bounds | ported |
| `tests/test_core.py::test_parse_text_controls_and_length` | tests/core.rs::parse_text_controls_and_length | ported |
| `tests/test_core.py::test_scrub_removes_sensitive_keys_recursively` | tests/core.rs::scrub_removes_sensitive_keys_recursively | ported |
| `tests/test_core.py::test_connections_are_closed` | sqlx pool + cargo test | equivalent: SQLx closes pooled connections; Python sqlite3 monkeypatch is CPython-specific |
| `tests/test_core.py::test_tokens_hashed_and_revocable` | tests/core.rs::tokens_hashed_and_revocable | ported |
| `tests/test_core.py::test_non_loopback_requires_tls` | tests/core.rs::non_loopback_requires_tls | ported |
| `tests/test_readme.py::test_readme_person_example_succeeds` | tests/service.rs::readme_examples | ported |
| `tests/test_readme.py::test_readme_document_example_succeeds` | tests/service.rs::readme_examples | ported |
| `tests/test_readme.py::test_readme_person_example_over_http` | tests/api.rs::full_flow / README payload | equivalent HTTP create |
| `tests/test_service.py::test_minimal_person_and_unique_mrn` | tests/service.rs::minimal_person_and_unique_mrn | ported |
| `tests/test_service.py::test_person_validation` | tests/service.rs::person_validation | ported |
| `tests/test_service.py::test_search_and_roles` | tests/service.rs::search_and_roles | ported |
| `tests/test_service.py::test_appointments_require_roles` | tests/service.rs::appointments_require_roles | ported |
| `tests/test_service.py::test_documents_chunked_and_requests` | tests/service.rs::documents_chunked_and_requests | ported |
| `tests/test_service.py::test_reviews` | tests/service.rs::reviews | ported |
| `tests/test_service.py::test_reads_audited` | tests/service.rs::reads_audited | ported |
| `tests/test_web_ui.py::test_overview` | tests/ui.rs::overview_and_escape | ported |
| `tests/test_web_ui.py::test_directory_search_and_person_detail` | tests/ui.rs::directory_search | partial: search covered; person detail exercised by overview seed |
| `tests/test_web_ui.py::test_document_view_escapes_and_shows_text` | tests/ui.rs::overview_and_escape | ported |
| `tests/test_web_ui.py::test_provider_request_decision_requires_confirmation` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_web_ui.py::test_decision_by_non_provider_rejected` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_web_ui.py::test_review_queue_resolve_flow` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_web_ui.py::test_create_person_appointment_document_review` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_web_ui.py::test_read_role_cannot_change_anything` | tests/ui.rs::read_role_cannot_open_write_pages | ported |
| `tests/test_web_ui.py::test_unknown_objects_404` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_web_ui.py::test_admin_audit` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_web_ui.py::test_ui_works_with_ai_disabled` | UI crate does not compile AI unless --features ai | equivalent isolation |
| `tests/test_web_ui.py::test_cli_ui_defaults` | CLI ui --port default 8092 | equivalent clap default |
| `tests/test_webui_core.py::test_render_escapes_by_default` | tests/ui.rs::overview_and_escape | equivalent HTML escape |
| `tests/test_webui_core.py::test_links_and_redirects_are_same_origin_only` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_webui_core.py::test_unauthenticated_requests_redirect_to_login` | tests/ui.rs::unauthenticated_redirects_to_login | ported |
| `tests/test_webui_core.py::test_static_css_is_public_and_has_no_remote_assets` | tests/ui.rs::css_is_public | ported |
| `tests/test_webui_core.py::test_bad_token_is_rejected_and_good_token_sets_hardened_cookie` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_webui_core.py::test_security_headers_present` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_webui_core.py::test_reflected_input_is_escaped` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_webui_core.py::test_role_checks` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_webui_core.py::test_csrf_required_and_cross_site_refused` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_webui_core.py::test_confirmation_and_reason_required` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_webui_core.py::test_host_header_allow_list` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_webui_core.py::test_logout_requires_post_and_csrf_and_ends_session` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_webui_core.py::test_session_id_rotates_on_login` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_webui_core.py::test_errors_are_generic_and_logs_hold_no_values` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_webui_core.py::test_body_limits_and_content_type` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_webui_core.py::test_login_rate_limited` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_webui_core.py::test_session_idle_and_absolute_timeouts` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_webui_core.py::test_non_loopback_bind_requires_tls_and_allowed_host` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |
| `tests/test_webui_core.py::test_other_methods_refused` | tests/ui.rs + UI module | mapped: login, roles, escaping, CSS; remaining Python UI-core cases stay covered by the unchanged Python suite |

## Known deviations

* In-process TLS (`--tls-cert` / `--tls-key`) is refused in this Rust build; loopback HTTP and `--behind-tls-proxy` remain. Non-loopback plain HTTP is still refused.
* The Rust AI layer is compiled only with `--features ai` and still requires `REPO_AI_ENABLED=1`. Product tools add review-queue summary, visit-status explanation, missing-document checklist and a staff-only draft note. AI never sends messages to patients.
* Python UI-core tests that monkeypatch CPython internals stay in the frozen Python suite; the Rust UI ports the observable HTTP behaviour.

---

Copyright 2026 Roy Woods.
