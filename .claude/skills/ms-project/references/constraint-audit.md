# Constraint and task-mode audit (VBA)

Lists every task that can stop logic from driving dates: a constraint other than *As Soon
As Possible*, a manually scheduled task, or an inactive task. Run it on a copy before each
baseline and each issue, then fix the tasks it prints.

How to run: View > Macros > Visual Basic (Alt+F11), Insert > Module, paste, run
`AuditConstraints`. Output goes to the Immediate window (Ctrl+G). Macros must be enabled
for the file; save the .mpp afterwards without the module if the client does not accept
macro-enabled files.

```vba
Sub AuditConstraints()
    Dim t As Task, n As Long, why As String
    For Each t In ActiveProject.Tasks
        If Not t Is Nothing Then
            If Not t.Summary Then
                why = ""
                If t.ConstraintType <> pjASAP Then
                    why = why & " constraint=" & t.ConstraintType & " " & Format(t.ConstraintDate, "yyyy-mm-dd")
                End If
                If t.Manual Then why = why & " manual"
                If Not t.Active Then why = why & " inactive"
                If t.TotalSlack < 0 Then why = why & " negative-slack=" & t.TotalSlack / 60 / ActiveProject.HoursPerDay & "d"
                If why <> "" Then
                    Debug.Print t.UniqueID & vbTab & t.ID & vbTab & t.Name & vbTab & Trim(why)
                    n = n + 1
                End If
            End If
        End If
    Next t
    Debug.Print n & " task(s) to review"
End Sub
```

Reading the output:

* `constraint=4` is *Start No Earlier Than*: usually set by typing a start date or
  dragging a bar. Reset to ASAP unless it is a real external date with a note.
* `constraint=2/3/5/7` (must start on, must finish on, start no later than, finish no
  later than) are hard constraints: replace a contract date by a *Deadline*.
* `manual`: set Auto Scheduled.
* `negative-slack`: the plan misses a constraint or deadline; show it, do not delete the
  date.

Check the constant names against your Project version's VBA object browser
(`PjConstraint`); the numbers are the MSPDI `ConstraintType` values.
