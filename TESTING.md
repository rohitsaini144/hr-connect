# HR Connect: testing report

Date of this run: 12 Dec 2026. Host: Windows, Python 3.12, Chrome for browser checks.

## Results
| Check | Result |
|---|---|
| Automated tests on SQLite | **113 of 113 pass** (about 65 s) |
| Same tests on real PostgreSQL 16 (embedded `pgserver`) | 111 pass in the full run. The 2 errors were tests that assume a SQLite file. They were fixed and the Phase 8 file was re-run on PostgreSQL: 23 pass, 1 skipped (SQLite backup command). |
| Live walkthroughs against the running app (`demo_walkthrough.py`, `demo_phase4.py` to `demo_phase8.py`) | 6 scripts pass, 40+ steps, real Chrome |
| Stored script-injection attempt through every screen | 33 views as 3 roles, nothing ran, text shown as plain text |
| Responsive (390 px phone, 768 px tablet), 12 screens each | All fit after one fix (Form Builder and Settings scrolled sideways on a phone) |
| Dependency vulnerability scan (`pip-audit`) | No known vulnerabilities |
| Load check, 1,500 candidates | Slowest request 1.3 s, most under 0.2 s. Budget 1.5 s |

Run them yourself:
```
python -m unittest discover -s tests            # SQLite
python tests/run_on_postgres.py                 # PostgreSQL (needs: pip install pgserver)
python tests/perf_check.py 1500                 # load
python tests/responsive_check.py                # needs the server running
```

## The 22 required business scenarios
| # | Scenario | Test that proves it |
|---|---|---|
| 1 | Recruiter creates candidate, HR Head is told | `test_1_recruiter_creates_candidate_hr_head_notified` |
| 2 | HR Head rejects, remarks kept | `test_2_reject_needs_remarks` |
| 3 | Sent back, recruiter corrects and resubmits | `test_3_send_back_edit_resubmit_approve` |
| 4 | Approved, HR can raise asset request | `test_request_only_after_approval_and_only_own_candidate` |
| 5 | Asset request reaches IT at once | `test_it_admin_notified_and_sees_items_hr_sees_status` |
| 6 | IT updates one asset, HR sees that asset's status | `test_assign_update_and_hr_visibility` |
| 7 | Employee Code entered, IT gets email task | `test_7_code_entry_rules_and_email_task_created` |
| 8 | IT creates email, HR can see it | `test_8_9_email_flow_assignment_and_history` |
| 9 | Email changed, history records old and new value | `test_8_9_email_flow_assignment_and_history` |
| 10 | DOJ change: notifications, task dates follow | `test_10_doj_change_history_notifications_and_sync` |
| 11 | Dropped: out of active queues, kept in history | `test_11_drop_removes_from_queues_but_keeps_everything` |
| 12 | Complete with BGV Pending | `test_12_complete_with_bgv_pending` |
| 13 | Complete with BGV Positive | `test_13_complete_with_bgv_positive` |
| 14 | BGV Negative blocks completion | `test_14_negative_bgv_blocks_completion` |
| 15 | Completed, then Negative: Blocked, history kept | `test_15_completed_then_negative_becomes_blocked_and_history_is_kept` |
| 16 | BGV not required: Not Applicable | `test_16_bgv_not_required` |
| 17 | IT cannot see CTC | `test_17_it_cannot_see_ctc_or_unapproved_candidates` |
| 18 | HR Head cannot see Super Admin confidential activity | `test_18_confidential_activity_hidden_from_hr_head`, `test_18_hr_head_cannot_read_super_admin_audit` |
| 19 | Module permission change takes effect | `test_19_super_admin_changes_module_permissions` |
| 20 | New mandatory custom field is enforced | `test_20_21_form_versioning`, `test_new_field_rules_apply_to_submissions` |
| 21 | Form change keeps old candidate data | `test_20_21_form_versioning`, `test_deactivated_field_stops_being_required_and_data_is_kept` |
| 22 | Recruiter cannot edit another's candidate | `test_22_recruiter_cannot_see_or_edit_others_candidates` |

All 22 are covered by automated tests that pass on both databases.

## Security review (Phase 8)
| Risk | What stops it | Proof |
|---|---|---|
| Reaching data without signing in | Every API route checks sign-in on the server | `test_every_api_route_requires_sign_in` tries every API route (71 route and method pairs, 3 public) |
| Forged requests from another website (CSRF) | Custom header required on every changing route, plus SameSite cookies | `test_every_changing_route_demands_the_csrf_header` |
| A role doing Super Admin work | Server-side permission check on each route | `test_super_admin_only_routes_refuse_every_other_role` (14 routes x 5 roles) |
| Guessing passwords | Account locks after 5 failures (15 min). One network address is blocked after 30 failures in 15 min. | `test_lockout_after_five_failures`, `Throttle` tests, live demo step 5 to 7 |
| A stolen or old session | Password change, reset, deactivation or role change ends every older session. Tampered cookies are rejected. | `Sessions` tests |
| SQL injection | Every value is a bound parameter. Sort columns come from a fixed list. `LIKE` input is escaped. | Injection strings in search, sort, report filters |
| Script injection (XSS) | All text is escaped before display. Scripts may only come from the app's own file. | Live check: planted attack text in 12 kinds of field, 33 views, nothing ran |
| Spreadsheet formula injection | Cells starting with `= + - @` are saved as text | `test_excel_cannot_run_formulas_from_data` |
| Secret data to the wrong role | CTC fields, BGV, HR remarks, drop reasons, approval history hidden by role in every list, report and notification | Phase 3, 5, 6, 7 tests |
| Leaking error details | Errors return a generic message and a request ID, never the cause | `test_server_errors_hide_details_and_carry_a_request_id` |
| Unsafe production settings | App refuses to start without HTTPS cookies, a long secret and PostgreSQL | `Production` tests |
| Changing history | History tables reject UPDATE and DELETE inside the database | `test_history_tables_are_immutable` |
| Duplicate codes or emails via a bug | Unique indexes in the database itself | `Integrity` tests |
| File upload attacks | No file upload exists, so there is nothing to attack | Not applicable |
| Outdated libraries | `pip-audit` clean today. CI scans on every push. | Run on this build |
| Public Supabase API reading tables | Row Level Security on, no policies | Written into the schema. Not tested against a live Supabase. |

## Performance (1,500 candidates, SQLite, a busy laptop)
| Request | Seconds |
|---|---|
| Candidate list, search, dashboards, charts | 0.01 to 0.10 |
| Most reports | 0.10 to 0.17 |
| Onboarding pending activities | 1.26 (grows with open candidates) |
| Excel export of 1,350 rows | 1.1 |
| First Excel export after a restart | 1.4 (loads the library) |
| 4 users hitting 5 screens in parallel, 8 rounds each | no server errors |

## Not tested. Please read.
1. **A real Supabase project and a real Render deploy.** No account was available. The SQL and code run on a real PostgreSQL server, and Supabase sign-in is tested against a stand-in server. Expect small surprises on the first real deploy and do it with fake data first.
2. **The Docker image and gunicorn.** Neither was built or run here (no Docker on this machine, and gunicorn does not run on Windows). The files follow the standard pattern.
3. **The GitHub Actions workflow** has never run on GitHub.
4. **A real backup and restore on Supabase.** The SQLite backup is tested. The PostgreSQL script and restore drill are written but not run.
5. **Mobile devices.** Layout was checked in Chrome at phone and tablet widths, not on real phones.
6. **Other browsers.** Only Chrome was used.
7. **Heavy load.** Tested at 1,500 candidates and 4 parallel users on SQLite, not at thousands of users on Supabase.
8. **An outside security audit or penetration test** has not been done. For a system holding salaries and background checks, get one before wide rollout.
