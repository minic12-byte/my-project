# Resources

Open-source libraries for reading XER and other P6 files in code. Check that a project is
maintained and matches your P6 version, file type and license needs before depending on
it. Test on a real export from your own P6 version first.

## XER and P6 file libraries

| Repository | Language | Use |
|---|---|---|
| [joniles/mpxj](https://github.com/joniles/mpxj) ([docs](https://www.mpxj.org/)) | Java, .NET, Python (`pip install mpxj`, needs a Java runtime) | Reads XER, P6 XML (PMXML), MPP, MSPDI and many other formats into one object model; writes XER (since 11.3.0, April 2023), PMXML, MSPDI and others. .NET package: `MPXJ.Net` (the `net.sf.mpxj` NuGet packages are no longer published from 14.0.0). Best for converting between P6 and Microsoft Project |
| [jjCode01/xerparser](https://github.com/jjCode01/xerparser) | Python (`pip install xerparser`) | Pure-Python XER reader: projects, WBS, activities, relationships, calendars, resources. Light, no Java; good for scripts, checks and reports |

## Choosing

* **xerparser**: XER only, in Python, with no Java. Quick quality checks, exports to
  pandas or Excel, comparing two updates.
* **MPXJ**: other formats as well (P6 XML, MPP), conversion between P6 and MS Project, or
  Java and .NET code. Its object model is the same for every format.
* Neither one writes back into a live P6 database. To change a schedule, import a file
  in P6 and check the result there.
* Before any parsing, `scripts/xer_summary.py` in this skill gives the version, options
  and global data of a received XER with no dependencies.

## Minimal examples

xerparser (check the attribute names for your version):

```python
from xerparser import Xer

xer = Xer.reader("update_2026-12.xer")
for project in xer.projects.values():
    print(project.short_name, project.data_date, len(project.tasks))
    for task in project.tasks:
        print(task.task_code, task.name, task.status, task.total_float)
```

MPXJ from Python (the Java package is `org.mpxj` from MPXJ 14.0.0, May 2025, and
`net.sf.mpxj` before; the Maven group ID is still `net.sf.mpxj`. MPXJ changelog, last
verified: 2026-12-17):

```python
import jpype
import mpxj  # noqa: F401  (adds the MPXJ jars to the class path)

jpype.startJVM()
from org.mpxj.reader import UniversalProjectReader

project = UniversalProjectReader().read("update_2026-12.xer")
for task in project.getTasks():
    print(task.getActivityID(), task.getName(), task.getStart(), task.getFinish())
jpype.shutdownJVM()
```

An XER with several projects: `UniversalProjectReader` returns the first project only.
Use `PrimaveraXERFileReader().readAll(...)` to get every project (check).

## XER file notes

* An XER is tab-separated text. The first line is `ERMHDR` (with the P6 version and
  export date). Each table starts with `%T` (table name), `%F` (field names) and `%R`
  (one row per record). The file ends with `%E`.
* Key tables:
  * `PROJECT`: project, including the data date.
  * `PROJWBS`: WBS.
  * `TASK`: activities.
  * `TASKPRED`: relationships.
  * `CALENDAR`: calendars.
  * `RSRC` and `TASKRSRC`: resources and their assignments.
  * `ACTVCODE` and `TASKACTV`: activity codes.
  * `UDFVALUE`: user-defined field values.
* Exports are often Windows-1252 rather than UTF-8. Read with a fallback encoding when
  names contain accents.
* Durations and float in `TASK` are stored in hours. Convert to days with the activity
  calendar's hours per day, not a fixed 8.

## New projects (2026)

Created in 2026. Young projects: check recent activity, issues and license before
depending on one.

### Also useful

| Repository | Use | Created |
|---|---|---|
| [nizarhamza/p6-mcp](https://github.com/nizarhamza/p6-mcp) | P6 MCP server: critical path, DCMA 14-point, write-back | 2026-10 |
