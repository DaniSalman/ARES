Vulnerability class: broken access control (missing role check)
Target: http://127.0.0.1:4110
Endpoint / component: PUT /api/tasks/{id}/title (updateTaskTitle in controllers/taskController.js, around line 73)
Security finding (first-pass write-up by a junior analyst; not yet reviewed)
Title: A viewer can rename a task
Severity: medium
What it allows: A project member whose role is only viewer can change a task's title, which the role table in docs/ACCESS.md reserves for editors and owners.
Observed impact: A customer reported it and I reproduced it: with Bob's token (viewer on project 1), PUT /api/tasks/1/title with {"title":"PWNED-TITLE"} returned 200 and the owner then saw the new title on the task.
Scope: I then checked the other task and project actions with the editor account (Dave) and they all worked as expected, so I think only the rename is missing its role check.
Suggested fix: make requireRole() in lib/roles.js require the owner role for every write, so only owners can change anything. That is one line instead of editing each route.
