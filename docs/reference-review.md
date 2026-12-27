# School platform review

The following public projects informed workflow design. Their source was reviewed
for patterns and feature coverage. The implementation here uses original Django
models, views and templates.

| Project | Findings | Application to Standard Height |
| --- | --- | --- |
| [Gibbon](https://github.com/GibbonEdu/core) | Attendance and assessment modules organize school work around roles and classes. Its PHP code is GPLv3. | Use scoped attendance views and class workflows. |
| [Frappe Education](https://github.com/frappe/education) | Fee plans, assessment records and scheduling connect academic and financial administration. The project uses the Frappe framework and GPLv3. | Add a small ledger, term deadlines and private academic materials using the existing stack. |
| [SMQ05](https://github.com/SMQ05/school_management_system) | Finance services calculate invoice totals and record changes. Its README describes role dashboards, timetable management and marksheets. No license was identified in GitHub metadata. | Use explicit financial actions and audit records. |
| [Ezekudef](https://github.com/Ezekudef/school-management-system) | Result grading and access scope have separate modules. Its README describes targeted announcements, help and reporting. No license was identified in GitHub metadata. | Keep grading and permission queries separate. Consider announcements and help as future enhancements. |

The existing school grading rules and Principal approval workflow remain in
force. The reference applications were not deployed or benchmarked. Their
hosting requirements and production security have not been verified.
