# Archive

This folder holds superseded, historical, and temporary build artifacts segregated from the active project workspace. Nothing in `archive/` is imported by the application, test suite, or CI checks.

| Subfolder | Tracked in Git? | Contents |
| --- | :---: | --- |
| `superseded-inputs/2026-11-05/` | Yes | Superseded v3 workbook, v2.1 proposal, and 47-scenario test suite (replaced by `references/incoming/2026-11-13/`). Preserved for provenance and hash history. |
| `superseded-reports/` | Yes | Older duplicate development reports and 2026-11-13 logs (`initial-v3.3/`, `screening-initial/`, `evidrava-screening-queue-2026-11-16/`, early test/session logs). |
| `old-releases/` | No (gitignored) | Previous local release ZIPs, wheels, and wheel-build folders moved from `dist/`. Safe to delete to reclaim ~77 MB. |
| `old-build/` | No (gitignored) | Previous `setuptools` temporary build directory moved from `build/`. Safe to delete. |
| `playwright-logs/` | No (gitignored) | Temporary browser automation snapshots and console logs moved from `.playwright-mcp/`. Safe to delete. |

The active base paper PDF is stored separately at [`references/base-paper/Luo_2026_PLOS_One_e0343442.pdf`](../references/base-paper/Luo_2026_PLOS_One_e0343442.pdf).
