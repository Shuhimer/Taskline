# Taskline User Guide

English · [한국어](user-guide.ko.md) · [日本語](user-guide.ja.md)

Taskline selects English, Korean, or Japanese from your browser language by default. Use the language switch on the sign-in screen or in the sidebar to choose a language; your selection is saved.

Taskline helps your team create projects, take on tasks, and track progress. Home shows the projects you can access.

**Quick links**: [Kanban](#working-from-the-kanban-board) · [Task details](#comments-and-attachments) · [Dashboard](#status-and-change-history) · [Work schedule](#work-schedule) · [External connections](#connecting-external-tools-and-agents)

## Getting started

1. Open the Taskline address provided by your team. For installation and startup, see the [installation guide](install.md).
2. Select **New here? Create an account** and enter your name, email, and password. If a **Sign-up code** field appears, use the code provided by your team.
3. On **Home**, select a project card or select **New project** to create one. A project opens on the **Kanban board**. The first tab, **Summary**, shows monthly completion trends and overdue tasks. Select **Project summary** at the top to expand the description and totals. Use the Taskline logo, **Home** button, or breadcrumb to return to project selection.

![Home showing unclaimed and in-progress task counts for two projects](images/user-guide/en/home.webp)

Review the workload on a card, then select the project name to open its Kanban board.

## Creating tasks

- Select **New task** at the top of a project. Enter a title and, optionally, a description and priority. Select one or more attachments before submitting. Review the filenames and remove any you do not want to send.
- Select a **Parent task** to create it beneath another task. You can also use **Add subtask** on an existing task in the **Task tree**.
- Only leaf tasks, which have no children, appear as Kanban cards. Adding the first child turns the card into a parent whose status and progress are calculated from its children. Complete or release an in-progress leaf task before dividing it into subtasks.

![New task form with title, schedule, tags, and parent selection](images/user-guide/en/new-task.webp)

Regular tasks default to today's date for both planned start and deadline. To add work under a group, select it in **Parent task** at the bottom.

### Organize work without a deadline

Choose **New task → Group** to organize work such as “Identity and access”. Give the group a title and select **Create group**. Project developers and administrators can add groups. Public requests create regular tasks.

![Creating a group without schedule or priority controls](images/user-guide/en/group-create.webp)

Use **Add subtask** to place tasks or nested groups in the folder. An empty group stays in the tree and shows a dash for progress. Groups never become Kanban cards or count towards workload, late work or deadline reminders. Comments, mentions, attachments and tags still work.

![The folder stays neutral while a late child is highlighted](images/user-guide/en/group-tree.webp)

The WBS bracket spans visible subtask dates. It does not set a group deadline. Regular parents above a group still inherit the latest deadline from the work below it. Grouping two of three sibling tasks at 20%, 40% and 90% shows 30% for the first two and keeps overall progress at 50%.

![Subtask date ranges shown as brackets in WBS](images/user-guide/en/group-wbs.webp)

**Existing tasks stay regular.** A project administrator can open an unassigned task in the queue or a regular parent and select **Convert to group**. Confirm to clear its own schedule and reset priority. This preserves the ID, children, files and discussion. Tasks linked to recurring rules cannot be converted. **Convert to task** restores the usual parent deadline calculation, or creates an unscheduled queue item if the group is empty. Previous dates are available in history.

For CSV, use `task_kind=group` with blank dates and priority. Use `task` for regular work. Older files without the column still create regular tasks.

## Importing tasks from a file

1. Select **Import** at the top of the project.
2. Choose a UTF-8 CSV or JSON file. To start with a template, select **Download sample CSV**.
3. To import beneath a particular task, select a **Parent task**, then select **Import**.

![Import preview showing the destination and counts by hierarchy level](images/user-guide/en/import.webp)

Check the destination and counts before importing. The example adds one top-level task and two children.

Only `title` is required. A top-level row has `depth` 0; place each child after its parent at one level deeper. Omitted depth defaults to top level. Enter `planned_start` and `due_date` as YYYY-MM-DD, such as `2026-12-01`. If both dates are blank, legacy CSV rows without a type use the import date. Explicitly typed rows keep both dates blank. In an empty project, **Download sample CSV** contains one group and two scheduled tasks. In an existing project it contains up to five tasks in tree order, including titles, hierarchy, descriptions, priorities, and planned dates. Importing it again creates new tasks. A file can contain up to 500 tasks.

## Practice with the sample

1. Create a practice project.
2. Under **Import**, load the file from **Download sample CSV**. In the **Task tree**, check that the two sample children are under the account group.
3. On the **Kanban board**, claim the first child, open its title, add a comment, and attach a file.
4. Drag that card to **Done**. Find it under **Done**, then check that its parent is 50% complete in **WBS**.
5. Drag the other child to **Rejected**. Find it under **Rejected**, then enable **Include done and rejected** in WBS and check that the parent is complete at 100%.

## Working from the Kanban board

![To-do and in-progress cards with done and rejected areas on the right](images/user-guide/en/kanban.webp)

To take a task, drag a card from the left into **In progress**. Move finished work to **Done** at the upper right, and work that will not be done to **Rejected** below it.

| Current status | Actions |
| --- | --- |
| To do | Drag to **In progress** or select **Claim task** to assign it to yourself. Drag an unnecessary card to **Rejected** or use its reject button. |
| In progress | Drag your card to **To do** to release it, or to **Done** or **Rejected**. You can also complete it from the card or reject it from details. Releasing clears the assignee and returns it to To do. |
| Done or rejected | Select **Done** or **Rejected** on the board to open the corresponding list of leaf tasks. |

Card search covers title, description, assignee name, and task number. Enable **My tasks** to show only in-progress cards assigned to you. **Team workload** shows what each member is currently working on in the project.

## Viewing all tasks

Use **All tasks** in the project menu to see parents and leaf tasks together. Search by title, description, assignee name, or task number. Choose a status or enable **Leaf tasks only** to narrow the list, then select a title to open details. Tasks appear one per row, newest registrations first.

The **Tags** column shows each task’s task tags. Select a tag in a row to filter the list to that single tag, replacing any existing tag selection. Use **Clear tag filter** beside the task tag selector to remove it. The project’s **Tags** filter above the views also supports selecting multiple tags; tasks matching any selected tag appear.

![Status filters and list in All tasks](images/user-guide/en/tasks.webp)

To find a card that disappeared from Kanban, select **Done** or **Rejected** in the status filter.

**Open** is the default. Switch to **Done**, **Rejected**, or **All** to see closed tasks. **Return to queue** on a leaf task clears its assignee and returns it to **To do**.

If a search has no results, use **Reset filters** to return to the full list.

### Bulk edit

Tick several tasks in **All tasks** and choose **Bulk edit** to start, release, complete, reject or reopen them, assign them (project administrators), add or remove a tag, or set a due date for up to 200 tasks at once. The change is applied to all of them or to none: if any task cannot be changed, the dialog lists which ones and why, and nothing is modified.

## Comments and attachments

Select a task title on a card or list to open details. Enter a comment and select **Post comment**. Under **Attachments**, choose a file and select **Attach**; select its name to download it. Each file may be up to 10 MiB. PNG, JPEG, GIF, and WebP attachments can be previewed in task details when their decoded size is at most 20 million pixels. The preview uses a re-encoded first frame; the original remains available for download.

![Task details showing tags, parent, children, related tasks, attachments, and comments](images/user-guide/en/detail.webp)

Project and task descriptions support Markdown formatting; edit the source and view the formatted result in project summaries and task details.

Change progress at the top. Check tags, task relationships, and attachments on the left, and comments and recent history on the right. On desktop, the two panes scroll independently.

Developers and project administrators can comment and attach files even when they are not assigned. Requesters can do so on tasks visible to them; viewers cannot. Completed and rejected tasks are available in the same way through **All tasks**.

Kanban and All tasks search titles, descriptions, assignees, task numbers, and immediate parent names. For example, entering an assignee and a keyword finds tasks matching both words.

### Mentioning people

Type `@` in a comment and pick a name to notify someone who can see the task, even if they are not its creator or assignee. Only people who can see the task are offered; a requester can be mentioned only on their own request.

## Checking progress

![Three groups with indented child tasks](images/user-guide/en/tree.webp)

Use the arrow to the left of a group to expand its children. Enable **Leaf tasks only** to see executable work.

- In **Task tree**, collapse or expand parents and check child status. Enable **Include done and rejected** in the tree, WBS, or work status to see closed work.
- In **WBS**, use the arrow by a number to collapse or expand child rows. Select a task title or schedule bar to edit its **Planned start**. Leaf tasks can also have their **Due date** edited directly. A regular parent's **Due date · based on subtasks** is the latest child due date, including completed and rejected work. It propagates through multiple levels; if all child due dates are blank, it is unspecified.
- Actual start is recorded when work is claimed, and actual end when it is completed or rejected. Releasing or returning to the queue resets the current cycle's actual times while retaining planned dates. Historical actual times on existing tasks appear when recorded.
- Set the WBS **Scope** to **All tasks** for project totals, or select a parent to see progress for that subtree.
- The assignee can save an in-progress leaf task's progress in 10% increments. Saving 100% completes it and records the actual end time. Releasing or returning it to the queue resets progress to 0%.
- Parent progress is the **arithmetic mean of its direct children's progress**, excluding rejected children. If Design is 100% and Development is 40%, the parent is 70%, even if the groups contain different numbers of leaf tasks. Project progress averages the top-level regular tasks, counting through classification groups.
- A parent automatically completes when all included children are complete. If all children are rejected, the parent is also shown as rejected.

## Annual and multi-year schedules and task relationships

WBS opens with January through December of the current year. Enter a **Start month** and **End month** and select **Apply dates** to view multiple years on one axis. Scroll horizontally for long periods; task names remain fixed on the left. Select **This year** to restore the initial range. A task with only a start or due date appears on that date. Select a title to see planned and actual dates in details.

![Annual WBS with pastel group colors and schedule bars](images/user-guide/en/wbs.webp)

Compare hierarchy and progress on the left with planned periods on the right. For a report, enable **Apply colors** and select **Download PNG**.

In task details, **Task relationships** shows the current parent and direct children. Select a child title to open it. Selecting a new parent saves the change; choosing **None** moves the task and its subtree to the top level. When the last child moves away, its former parent becomes a To do card again. Its last calculated due date remains and can then be edited directly. Link a **Related task** to open or unlink it from either task's details. Related links are bidirectional references; progress is calculated from the parent-child hierarchy.

## Move tasks to another project

In task details, select **Transfer task**. In **All tasks**, check the rows to move and select **Transfer selected tasks**. Choose the destination, review the selection and its visibility, then select **Confirm transfer** or **Cancel**. Selected roots become top-level tasks in the destination.

Move one task or select multiple tasks for a bulk move to another project. Each selected task moves with its descendants. You need edit permission in both the source and destination projects. Task identity and history are retained; tags follow by name. An in-progress task assigned to someone who is not a destination member returns to the queue without an assignee. Related links to tasks outside the moved set are removed.

## Ordering, tags, and WBS time scale

In the tree and WBS, drag a row above or below a sibling to save its order. With a row focused, Alt plus the up or down arrow also moves it. Use **Task relationships** in details to move it to another parent.

Owners and administrators can save a project's name, description, and visibility, and add or rename task tags in **Project settings**. Deleting a tag also removes it from existing tasks. Developers can select multiple task tags in task details and when creating a task below priority. Select multiple tags in the filter to find tasks matching any of them. The tree also shows matching tasks' ancestor paths and children. Enable the relevant option to include done and rejected items.

If you change the general settings or feature switches and then close settings or switch sections, choose whether to save, keep editing, or discard your changes.

In WBS **View mode**, Annual displays year and month headings and task progress for the selected months. Auto fits the date axis from the earliest to the latest schedule among visible rows; changing scope or collapsed groups changes the range. Tasks with just one date appear on that date. Enable **Apply colors** at the upper right for pastel group backgrounds, lighter at deeper levels.

## Status and change history

Home lists most recently opened projects first. Leaf-task counts on cards include closed tasks. The project's **Summary** tab shows overall progress, counts by status, top-level group progress, in-progress work by assignee, overdue tasks, and deadlines within seven days. Select a group name or deadline title to open details. Summary and the overall dashboard include parent tasks in overdue and upcoming counts using due dates calculated from children. Groups closed because all children are completed or rejected are omitted from deadline lists. The completion trend counts distinct tasks completed in each of the last 13 months, including this month. A task completed twice in one month counts once; previous completion records remain if it is later deleted or returned to the queue.

![Project summary with status counts, completion trend, group progress, and deadlines](images/user-guide/en/summary.webp)

Select a deadline title to inspect overdue work. The same screen shows progress by group and work by assignee.

The **Dashboard** on the left aggregates projects in the same access scope as Home. Review overall work at the top and compare owners, member counts, and To do, In progress, and Done counts in the project table. **Deadlines to check first** shows up to five open parent or leaf tasks with the earliest deadlines. Global administrators can see every project. A project shows rain if it has overdue work, cloud if it has no overdue work but has a deadline from today through seven days ahead, and sun otherwise.

![Dashboard project workload and deadlines](images/user-guide/en/dashboard.webp)

Review overall unclaimed, in-progress, and overdue counts at the top, then identify the projects in the table below.

Task details show the latest 10 changes; select **Show full history** for older entries. An assignee can change progress on in-progress work at the top, and project owners and administrators can change its assignee there. Selections save immediately. Task name and description save when you leave the field or close the detail dialog. If saving fails, the dialog keeps your input so you can retry. Comment authors can edit comments and uploaders can replace attachments. History records creation and deletion, status, progress, assignee, order, hierarchy and related links, schedule, tags, comments, and attachments. For existing data, completed tasks with an end time appear in the trend. Comment and attachment badges total the current task and all descendants.

## Editing the same task at the same time

If you are not typing in the title, description or dates, the form follows changes other people save. If someone saves a field while you are editing it, your save is refused with a notice instead of overwriting their change. Choose **Use latest** to load their version, or **Keep mine** to save your text over it.

## Shared views and keyboard shortcuts

Bookmark or share the URL to return to the same tab and tag filters. In **All tasks**, the URL also includes the status and leaf-only filters.

Shortcuts work when you are not typing in a field or in a dialog: `/` searches tasks, `n` creates a task, `g` then `b`, `l`, `t` or `w` jumps to the board, All tasks, tree or Gantt chart, and `?` lists them.

## Project hierarchy

1. Open **Project settings → Relationships**. Choose a parent or child and confirm the link. You need direct administrator access to both active projects. If you can create projects, you can create a child here. If linking fails, retry the link using the project already created.
2. Check the inherited administrators. Owners and administrators of every active ancestor can administer the child, including its administrator-only documents. Developers do not inherit access. An inherited role alone cannot change links, archive or delete the project, transfer ownership or grant yourself direct administrator status.
3. Switch from cards to **Hierarchy** on Home. Each parent lists its children. The dashboard can show one project or include its descendants in both project and developer views.

![Project settings showing three linked children](images/user-guide/en/relationships.webp)

### Explore project relationships

In **Hierarchy**, collapse one branch without hiding shared projects under other parents. Search or filter by project labels, then turn on **Show parent paths** to see accessible ancestors.

![Expandable branches with a shared project](images/user-guide/en/hierarchy.webp)

In **Graph**, each connected project appears once. Arrows point from child to parent. Select a card to highlight its paths, press Esc to clear, or double-click to open the project. Drag the background to pan. Projects without visible links and archived projects are listed separately.

![Identity services and its two parents and two children](images/user-guide/en/graph.webp)

Each card shows its own project. Progress averages non-rejected leaf tasks. A dash means there are none. Overdue counts include open parent tasks. The assistant uses search and label matches, including your selection when it matches. Extra parent paths are for visual context.

**SVG** and **PNG** save all connected cards, including those outside the viewport, highlighted paths and any dashed parents you chose to show. If access or data changes, review the refreshed graph before saving again. Use SVG for large graphs.

Inside a project, **Include subprojects** opens a read-only combined view. Compare progress in Overview, browse tasks by project on the board, tree, Gantt chart and task list, or review workload, documents and work schedules. Open a task to work in its original project. Project-level actions such as creating a task and CSV export still target the current project.

![Current and combined progress with a per-project breakdown](images/user-guide/en/rollup.webp)

The combined view averages visible leaf tasks, excluding rejected work. Each project counts once even when several paths lead to it. The default single-project view retains its original hierarchical progress calculation.

Unlinking removes only that path of inherited access. Archiving pauses inheritance through that project until restoration. Deleting a parent removes its links. Children keep their owners, members, tasks, tags, documents and feature settings.

## Working across projects

### Project tags and filters

Project tags group projects across Taskline. They are separate from the **task tags** inside one project.

- Project owners and administrators add up to 10 tags per project under **Project settings → General**, or when creating a project. Pick an existing tag or type a new one. Suggestions come from projects you can open. The filter groups matching names regardless of capitalization, even if the tags were created independently. Removing the last use of a tag or deleting its last project removes the tag.
- If a save succeeds but the project cannot reload, choose **Retry** to refresh without saving again. If Dashboard cannot load a saved filter, choose **Try again** to reload projects or **Clear all tag filters** to see unfiltered totals.
- On **Home** and **Dashboard**, open **Project tags** to filter. Projects with any selected tag are shown, and every dashboard number and list, including **Developer workload**, is calculated from those projects only.
- Home and Dashboard share one filter. This browser remembers your last selection. Remove tags one at a time or select **Clear all tag filters** to see every project again.
- The project list in the sidebar is never filtered. You only see tags of projects you can open.


- In **Dashboard → My tasks**, review your incomplete tasks in due-date order, with undated tasks last. Select a title to open details.
- Use the copy-link icon at the upper right of task details to share a direct URL. The recipient's project permissions apply after sign-in. If the clipboard is unavailable, copy the displayed URL manually.
- Use **Gantt chart (WBS) → Download PNG** to save the current period and scope, including expanded rows, collapsed groups, and colors. If prompted that the image is too large, narrow the years or parent-task scope.

## Viewing developers' work across projects

In **Dashboard → Developer workload**, review work by developer across accessible projects. Project counts are based on membership in visible projects. All member cards appear initially. Totals show visible developers, people working, and in-progress and overdue tasks. Each card lists the leaf tasks that person has claimed, grouped by project and ordered by due date. Select a title for details. Personal overdue counts use each task's own due date. Owners and administrators are included in the member list.

![Developer work card with tasks in two projects](images/user-guide/en/developers.webp)

When a person participates in multiple projects, their card groups work by project.

Project workload bars are scaled to the largest workload among visible projects. Sort by overdue count, total workload, or in-progress count. Developer cards use the same scale for in-progress counts and separately show overdue counts. The project summary compares completion counts for this month and last month. When today falls within the WBS range, a today line appears in the chart and downloaded PNG.

## Project permissions and membership

![Members and permissions tab in project settings](images/user-guide/en/members.webp)

Enter a registered account's email and role at the top. Change a member's role or remove them using controls on the right of their row.

| Role | Capabilities |
| --- | --- |
| Global administrator (통합 관리자) | Manage settings and members of every project, and grant or revoke project creation, integrated viewer, and global administrator permissions under **Global permissions** on Home. The last global administrator must remain. |
| Integrated viewer (통합 뷰어) | Read every project, including private ones, without being added as a member. Cannot create or change anything. Granted by a global administrator. |
| Project creator (프로젝트 생성자) | Create a project on Home and become its owner. Separate membership is required for other private projects. |
| Project owner (소유자) | Manage the project's settings, members, tags, and document audiences, and change roles. The owner level is stored as the `admin` role in the API. |
| Project administrator (관리자) | Manage project settings and members. Ownership transfer remains restricted to the owner or a system administrator. |
| Developer (개발자) | Create tasks, edit schedules, claim, release, complete, reject, and return work to the queue; upload documents. |
| Viewer (뷰어) | Read tasks and documents shared with their access level. Cannot create, edit, comment, or attach. |
| Requester (요청자) | Create tasks and comment on or attach files to them, and see only the tasks they created and the subtasks under them. Cannot see members, other people's tasks, or internal documents. |

A project's **Public intake** setting lets any signed-in user act as a requester without being added. An integrated viewer with a requester membership is treated as a viewer. Tasks that have no recorded creator are visible to developers and owners only.

New projects default to **Approved members only**. With public intake, a signed-in requester sees only their own requests and their subtasks, including their attachments. Documents or wiki pages explicitly shared with everyone who has project access may also be visible. Before removing a member, complete or release their in-progress work. The owner retains administrator permissions in the project.

## Assignees, permissions, and availability

Project administrators can change the assignee of an in-progress leaf task to another project member. Administrators can delete completed or rejected leaf tasks and empty groups. Developer and administrator roles can be changed in **Project settings**. When an owner or global administrator transfers ownership to an existing member, the new owner receives the administrator role.

Set personal daily availability through `PUT /api/availability/me`. The default is 100% on weekdays and 0% on weekends. Saved values appear in the **Work schedule** of projects where it is enabled.

## Work schedule

Enable **Work schedule** under **Features** in project settings and save to add the tab at the end of the project tabs. Initially, view mode displays this month and next month side by side. Either arrow moves both months by one month. Today has bold text and a red border.

![Roster view displaying two months side by side](images/user-guide/en/roster.webp)

Read across a person's row. For example, moving forward from November and December displays December and January of the next year.

In edit mode, click a date to toggle it active or inactive. Drag a rectangle across dates and editable people to invert and save each cell in the selection once. Project administrators and owners can edit all members; developers can edit their own schedule. Schedules are stored by user and date, so the same member's schedule appears in other projects. Disabling the feature hides the tab in that project but preserves schedules.

Days with existing availability of 0% appear inactive (–); days above 0% appear active (●).

![Monthly date grid and per-user schedule management in edit mode](images/user-guide/en/roster-edit.webp)

Drag from one cell to another to select a rectangular range; each selected cell is toggled from its own previous state.

Select the circular arrow in the **Reset** column next to a member and confirm the name and month to set every day of that month to inactive. The reset also applies in the person's other projects.

In edit mode, toggle **Schedule members** below the table. This setting is shared across projects the user participates in. Excluded users are hidden from both view and edit tables and can be included again below; their previous schedules are preserved. Administrators and owners can configure project members, while developers can configure themselves.

## Recurring tasks and templates

Project owners and developers see **Recurring & templates** in the project header (not requesters, viewers, or archived projects).

**Templates** save a task together with all of its subtasks. Under **Templates**, choose a task, name the template, and save. With *Keep the schedule* selected, start and due dates are stored as days from the top task's start date. **Create tasks** applies a template from a start date you choose and shifts every date accordingly. A template holds up to 100 tasks and a project up to 50 templates. You can rename or delete a template if you wrote it or you own the project; a template used by a recurring rule cannot be deleted. To change what a template contains, save the task again as a new template.

**Recurring rules** create tasks automatically. A rule creates either one task (title, description, priority, and a due date a number of days after the start) or the tasks of a template. Choose a schedule such as every week on Monday at 09:00, or select *Cron expression* and enter five fields (minute hour day-of-month month day-of-week; lists, ranges, steps, and month and weekday names work, and when both day-of-month and weekday are given either may match). A schedule may not run more than once an hour. The time zone you pick decides what “09:00” means, including daylight-saving changes, and the form shows the next three run times before you save.

- Tasks are created as the rule's author, unassigned and in *To do*, with today's date (in the rule's time zone) as the start. For a template, the top-level tasks are the ones marked as created by the rule.
- If the server was down for several periods, only one set of tasks is created and the schedule moves to the next future time.
- *Skip a run while the previous task is still open* decides what happens when the task from an earlier run is still *To do* or *In progress*. Off (the default): a new task is created every time. On: that run is skipped and the rule shows why.
- Runs are skipped while the project is archived and continue after it is restored. If the rule's author leaves the project or loses developer access, or its template is deleted, the rule is paused and shows the reason; fix the cause (for example, choose another template) and select **Resume**.
- If creating the tasks fails, Taskline retries after 1, 5 and 15 minutes. If the last retry also fails, the rule waits for its next scheduled time and its author gets a notification.
- **Run now** creates the tasks immediately as you without changing the schedule. **Pause**, **Edit** and **Delete** are available to the rule's author and to project owners; other developers can see rules but not change them. Deleting a rule keeps the tasks it already created.
- A project can have up to 50 rules. Changes are recorded in the audit log.

## Project documents

New projects start with documents turned off. In **Project settings → Features**, select **Enable project documents** and save to show the document library and wiki. Turning it off hides both and blocks access through project links and APIs. Turning it back on restores access to retained content under its existing permissions. If the checkbox is unavailable, ask the server operator to configure document storage and enable the document service.

In **Documents → Library**, select **Upload document**, choose a file and its audience, and enter an optional title.

![Upload dialog with file, optional title and audience](images/user-guide/en/document-upload.webp)

Select the uploaded document to download versions, upload a new version, read extracted text or link a task. Project administrators can rename or archive documents.

New documents default to **Project members** (developers and administrators). Choose **Project administrators** to restrict access further. After upload, an author who is a project member can narrow the audience. Only a project administrator can widen it, including when an administrator previously restricted it. Only administrators can select **Everyone with project access** at upload or later, or upload a new version while that level is active. Confirming this audience makes the current version visible to everyone who can enter the project, including guests on public-intake projects. Guests see each replacement immediately. Private projects still require project access, and archiving hides the document.

The earlier per-version requester-sharing control remains available for a Developer-level document. It shares only the selected current file version; replacing or archiving the document hides that share. It does not change the document's access level or give requesters member access.

Requesters can search permitted current passages, including passages of a pinned Developer share; the AI-generated project overview remains for project members only. When project documents are enabled and the server operator has configured a model and enabled document model access, the worker automatically recommends a scope for indexed current versions, including existing documents. Review it before changing the level: a recommendation never grants access. The document author must still be a project member; an effective administrator may also change it.

Taskline retains the latest three versions of each document, including the current version. Uploading a new version removes the oldest version beyond that limit. Removed versions and passages cannot be opened or downloaded; links and citations to them become unavailable.

The library distinguishes searchable documents, files still processing, storage-only formats, and extraction failures. A successfully stored file can be downloaded in any of these states. Retry is available after a temporary storage failure or an interrupted job. A scanned PDF without extractable text may require OCR before upload. This release does not extract XLSX, PPTX, or HWPX content. Uploading a newer version changes which version is current; previous retained versions remain available to authorized members.

![Document library with a selected document and its versions](images/user-guide/en/documents.webp)

### Find and use a document

Select a file in **Documents → Library** to preview the selected version automatically. Taskline renders UTF-8 Markdown (`.md` and `.markdown`, up to 256 KiB) without raw HTML or embedded image requests. Select a PNG, JPEG, GIF or WebP file to preview it, then click the image to open it in a new tab. Preview and text indexing are independent.

**Search documents, wiki and overview** finds accessible passages, published wiki pages and the published project overview. Select a passage to open the matching version. If a section is unavailable, use **Retry**. Search by title or filename in the library. Use the status cards or the **Document status** menu to narrow the results.

- **Version** switches between indexed versions. Select a passage to focus on it. **Compare versions** shows changes in extracted text when at least two indexed versions are available.
- **Create from document** lets editors create a linked task or an unpublished wiki draft from the current version. Enter a title and content. Taskline adds the source reference and version. For administrator-only sources, confirm that members may see the new task text. The document keeps its access level.
- **Links and references** shows related items you can open. Enter `[[document:12]]`, `[[task:34]]` or `[[wiki:56]]` in a document or task description or a wiki page, using IDs from the same project. Wiki references appear after publication. On the current document, **Change impact** lists affected tasks and wiki pages and flags a published overview that needs review.
- **Ask AI** prepares a message for the selected indexed version. Review and send it to request a summary with citations. Editors can also request a task or wiki draft proposal for the current version.

Project administrators can see retained versions and storage use in **Library**. Select **Extraction failed** and open a document to see the cause and retry eligible failures. Select **Audience review** to inspect suggested changes.

### Configure document AI

To configure AI for this project, open **Project settings → Features**, change the relevant settings and save.

- **Allow AI access to documents** (system administrators only) lets the assistant use documents you can read, published wiki pages and the published project overview. It can list recent indexed documents and report how many are awaiting indexing or failed. Wiki and overview drafts stay out of its answers.
- **Enable project overview generation** is managed by project administrators. When indexing finishes, the worker generates a suggestion from documents visible to developers. For previously indexed files, select **Documents → Wiki → Project overview → Generate suggestion**. Generation requires both settings, enabled project documents, and a configured model. The worker indexes new files. For indexed files, the API can pick up a queued suggestion automatically. Wait for the status to update without resubmitting. Manual suggestions use your Taskline language (the browser language in Auto mode). Automatic suggestions use the language of the user who uploaded the file or new version. The result is shared across the project. Review the suggestion before applying it to the draft and publishing. Changes to sources can mark an overview as stale.
- In **Documents → Wiki**, administrators can always open **Project overview** at the top of the page list to create a draft or review an AI suggestion. Members see the entry only when a publication is available to them. Guests cannot access it.
- Administrators can confirm **Reset overview** to remove the publication, draft, unsaved edits and AI suggestion and discard pending generation results. The entry stays available to administrators. Publication history, source documents and other pages are preserved.

Saved changes override the server defaults for this project. The server controls embeddings and document access recommendations separately. See [installation](install.md#optional-project-documents). The assistant can also use the **Work schedule** when enabled, independently of the document settings.

### External MCP document access

1. As a system administrator, open **Home → Global permissions** and confirm **Allow external MCP**.
2. In each project with documents enabled, a project administrator opens **Project settings → Features**, selects **Allow external MCP document access** and saves.

Both switches default to off. Taskline saves them in PostgreSQL and applies changes on the next call without an API restart. This is independent of the built-in assistant. External tools use the token owner’s permissions and token scope.

## Wiki pages

![Published Markdown page with an inline release workflow diagram](images/wiki-pages.png)

In **Documents → Wiki**, project members can create multiple pages. Select **New page**, enter a title and Markdown content, and create a draft. The author or an effective project administrator can edit the draft; save it before publishing. Choose the published audience: project members, project administrators, or everyone with project access. Only a project administrator can publish to everyone, which includes signed-in public-intake guests; confirm the audience when prompted. Page visibility never grants access to a private project. Administrators can archive or restore pages.

When you leave a wiki editor with unsaved changes, you can save the draft, keep editing, or discard the changes. If another editor has saved a newer draft, compare it with your text before saving again. Saving a draft leaves the published page unchanged.

While creating or editing a draft, use **Insert image**, paste or drop an image into the editor, or select an image version from a document you can access. Images must be PNG, JPEG, GIF, or WebP, at most 10 MiB and 20 million decoded pixels. The inserted Markdown points to an authorized project image; images from arbitrary external addresses are not displayed. Readers can enlarge an image, and access is checked when it is requested. Select **Published history** to open an accessible earlier revision. Page links use `?wiki_page=<id>` and revision links add `&wiki_page_revision=<revision>`; a reader must still have access to the project and the relevant published revision. An archived or no-longer-accessible page or revision may no longer open.

When the assistant cites a wiki page, select the source to preview the authorized publication in the conversation. Use **Open full wiki page** for its permalink. An uploaded wiki image remains with the revisions that use it. An image linked from the document library also requires access to the original file version and becomes unavailable if that version is removed.

## Notifications and My requests

Select **Notifications** in the sidebar to see what needs your attention: tasks assigned to you, new comments on tasks you created or work on, status changes on your requests, new requests in projects you work on, deadline reminders (overdue or due within a day, once per task per day), and long AI answers that finished while you were elsewhere. Select an item to open the task, or **Mark all as read**. Notifications are kept for 90 days, and you only receive those for projects you can still access.

Requesters open **My requests** first. It lists the requests they created and their subtasks with status (Received, In progress, Done, Rejected), assignee, due date, and progress, and starts a new request from the same screen.

## Archiving, deleting, and exporting projects

A project owner, project administrator, or system administrator can archive a project from **Project settings → Features**. An archived project is read-only for everyone, is marked as archived in lists, and leaves the dashboards. Open it to see the banner and **Restore project**. **Delete permanently** is available only for archived projects, only to the owner or a system administrator, and requires typing the project name; it removes all tasks, files, and documents.

Select **Export CSV** in the project header to download the tasks you can see (requesters get only their own) in the same column layout as import, plus status, assignee, and progress. Text that begins with `=`, `+`, `-`, or `@` is prefixed with an apostrophe so spreadsheets do not run it as a formula.

## Sign-in protection and account recovery

After five failed sign-ins for an email address within 15 minutes, or 30 from one network address, further attempts return "Too many sign-in attempts" until the window passes. A successful sign-in clears the email address's count. Sign-up is limited to ten attempts per hour per network address.

With local sign-in, a system administrator can create a password reset link under **Global permissions → Password reset link**. The link works once for one hour; share it with the account owner directly. Using it signs the account out everywhere. **Permission change history** in the same dialog lists who granted or changed administrator, integrated viewer, project creator, owner, and member access.

## AI agent

Expand **Scope and tools** to check the active view, filters and tools. Home and dashboard summaries default to the filtered projects (up to 500 IDs). Ask explicitly for all accessible projects to broaden the search. When the agent asks a question, answer it or dismiss it to start a different request. If delivery is uncertain, check the original target before retrying. Sending as new uses the current screen and may repeat a change.

After uploading a readable document, check its name, version and indexing status in the assistant header. Wait for **Searchable** before asking for a summary. **Project settings → Features** shows the configured model status, the document MCP setting, the last worker check-in and indexing counts. **Model configured** means a model name is set. Under **AI service status**, select **Test model connection** to send a short prompt without project data. Check the response time or the failure message.

If the assistant asks a follow-up question and you change screens, it keeps the original target and turns off automatic changes for that reply. Review the proposal before applying it. If delivery is uncertain, **Retry original request** resends the same request with its original target and automatic-apply setting. Check those details before retrying.

Drag the left edge of the AI panel to resize it. With the divider focused, use the left arrow to widen the panel and the right arrow to narrow it. Taskline remembers your preferred width in this browser.

Each project, and the Home screen, has its own conversation. Moving between projects, tabs, or reloading the page keeps the conversation, the message you were typing, the automatic-apply setting, and any answer still being prepared; the answer is saved on the server even if you close the tab. Proposed changes and the agent's questions reappear when you return, and a proposal you already applied shows as **Applied**. While another conversation is still answering, the panel header says so. Each person can have two answers in progress at once and about ten requests per minute; beyond that the assistant asks you to wait. An answer whose server stops reporting for two minutes is shown as failed. To start over, select **New conversation** in the panel header; it permanently deletes that project's (or Home's) saved conversation and your draft, and is unavailable while an answer is still being prepared. Other projects' conversations are not affected.

Open **AI agent** at the upper right of Home or a project and ask, for example, “Summarize this year's deadlines by assignee” or “Create a customer interview task.” On Home it works across accessible projects; in a project it uses that project. Review the target and inputs in a proposed change, then select **Apply**. Choose files directly for uploads and issue tokens through token management. You can move between Kanban and WBS with the panel open. AI conversation history is saved for 30 days per account and project; Home has its own history. This retention limit applies only to AI conversations; task comments and task change history are not removed by the conversation cleanup. Closing the panel preserves your draft in the current browser session. Saved proposals and questions return with the conversation; applied proposals are marked **Applied**.

The agent can use the current project, view, open task and available filters to interpret references to what you are looking at. For example, open a task and ask, “Add a subtask to this task called Prepare interview questions.” Review the proposed parent and task before applying it. Screen context helps interpret the request; check the response when the intended scope matters.

On the **WBS**, try “Show April through June 2027” to change the calendar range, or “Which tasks in this branch are overdue?” to review the selected subtree. On the **Kanban board**, try “Claim the login test for me” or “Mark TASK-042 complete.” Task changes follow the board’s permissions and status rules.

![AI panel open beside Kanban with a message field at the bottom](images/user-guide/en/agent.webp)

Once an administrator configures the LLM connection, use the lower-right input to ask, for example, “Summarize overdue tasks.”

The agent looks up information using tools and asks follow-up questions when needed. Select an offered choice or type an answer. Enter sends; Shift+Enter inserts a line break. Expand **Tools used** to inspect actual results. Enable **Apply changes automatically** to execute requested work changes with the current account's permissions and reflect them on screen.

In a new project conversation, select **Project status report** to review visible leaf tasks, overdue work, assignments and upcoming deadlines. To save the report, ask for a Markdown document or an unpublished wiki draft. With project documents and the AI integration enabled, developers and admins can review the text and select **Apply**. Documents created by admins start as admin-only. Developer-created documents start at developer access. Publishing a wiki page is a separate step.

## Connecting external tools and agents

Reissuing a token starts with its existing scope and tool selection. Check any expansion before confirming. Test the issued token in Taskline, then run `tools/list` from your client to verify network access. Project settings control document access separately for the built-in assistant and external MCP clients.

Choose **Read only** for reporting. Select **Read and write** for changes. To narrow access further, limit the token to selected tools such as `project_report`. These restrictions also apply to REST. In **Execution history**, filter the last 30 days of dispatched tool calls by AI agent or MCP. System administrators can select **All users**. The log excludes prompts, document text and response bodies.

Open the account menu at the lower left and select **API token** to issue a token to connect external tools. Copy it immediately and store it in a secret store. It is valid for 90 days; reissuing or revoking it immediately invalidates the old token. Operations using the token remain subject to the account's current permissions.

![API token dialog showing the MCP server address and copy Codex configuration button](images/user-guide/en/connect.webp)

The **MCP server URL** reflects the service address in the current browser. Open Taskline at a deployment address accessible to the external agent before copying the configuration.

For REST API, MCP, and Codex connection instructions, see the [integrations guide](integrations.md).

For administrators configuring company sign-in or a member directory, see [Internal sign-in and directory integration](internal-directory.md).

## Two-step verification

Turn it on from the account menu (click your name at the bottom of the sidebar) → **Two-step verification**: confirm your password, add the key to an authenticator app, and enter the code. Save the 10 recovery codes shown once; each works one time if you lose your phone. At sign-in you enter the app's code after your password. To turn it off you need your password and a code. If you lose both the app and the recovery codes, ask an administrator to reset it. The option appears only when your administrator has enabled it.

## Dark mode

Taskline follows your device's light or dark setting. To choose yourself, use the **Color theme** menu in the account menu at the bottom of the sidebar (or on the sign-in page): System, Light or Dark. The choice is remembered in this browser only.

## Operational safeguards

System administrators can open **System status** to see pending deliveries, retries and failures over 24 hours. **Last verified backup** retains the previous successful report when a new attempt fails. The size covers the database and local files. Check the bucket separately for S3.

![Example of a verified backup and worker status in System status](images/user-guide/en/system-status.png)

The assistant and MCP check tool inputs including nested fields and list items. Manage project tags in **Project settings**. For an invalid input, refresh the tool list and use only the advertised fields.
