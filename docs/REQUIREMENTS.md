# Visittray requirements

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0. Feature hold in effect.

| ID | Requirement | Status | Verified by |
|---|---|---|---|
| F-1 | Create/search/read people with minimal fields | done (E-7 fixed) | test_readme, test_service |
| F-2 | Provider specializations | done | test_api |
| F-3 | Appointments with role checks | done | test_service |
| F-4 | Documents with long text | done | test_service |
| F-5 | Provider request approve/reject | done | test_service, test_api |
| F-6 | Unlinked-document review queue | done | test_service |
| F-7 | Parity with original Visittray | **on hold** — original source not available | — |
| S-1 | Per-actor tokens with roles; actor from token | done | test_api |
| S-2 | Reads audited | done | test_service |
| S-3 | Connections closed; body cap; bounded lists | done | test_core |
| S-4 | TLS option; non-loopback plain HTTP refused | done | test_core, test_cli |
| S-5 | Encryption at rest; per-patient access control | not provided | — |
| N-1 | Python 3.10–3.13, stdlib only | done | CI matrix |
