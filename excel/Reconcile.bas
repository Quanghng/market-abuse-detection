Attribute VB_Name = "Reconcile"
' Front-office vs back-office trade reconciliation in Excel.
' Same matching as src/reconcile.py (the tested reference): match on trade_id and list
' missing trades, duplicates, quantity and price mismatches on a new "Breaks" sheet.
Option Explicit

Private Const PRICE_TOLERANCE As Double = 0.0001  ' keep equal to recon.price_tolerance in config.yaml
Private Const COL_ID As Long = 0                  ' file columns: trade_id,ts,symbol,qty,price
Private Const COL_QTY As Long = 3
Private Const COL_PRICE As Long = 4

Public Sub ReconcileTrades()
    Dim foPath As Variant, boPath As Variant
    foPath = Application.GetOpenFilename("CSV files (*.csv),*.csv", , "Pick the FRONT-OFFICE trade file")
    If VarType(foPath) = vbBoolean Then Exit Sub
    boPath = Application.GetOpenFilename("CSV files (*.csv),*.csv", , "Pick the BACK-OFFICE trade file")
    If VarType(boPath) = vbBoolean Then Exit Sub

    Dim fo As Object, bo As Object
    Set fo = ReadTrades(CStr(foPath))
    Set bo = ReadTrades(CStr(boPath))

    Dim ws As Worksheet, r As Long, id As Variant, f As Variant, b As Variant
    Set ws = Workbooks.Add.Worksheets(1)
    ws.Name = "Breaks"
    ws.Range("A1:D1").Value = Array("trade_id", "break_type", "front_office", "back_office")
    r = 1

    For Each id In fo.Keys
        f = fo(id)
        If Not bo.Exists(id) Then
            AddBreak ws, r, id, "missing_in_back_office", 1, 0
        Else
            b = bo(id)
            If b(0) <> f(0) Then AddBreak ws, r, id, "qty_mismatch", f(0), b(0)
            If Abs(b(1) - f(1)) > PRICE_TOLERANCE Then AddBreak ws, r, id, "price_mismatch", f(1), b(1)
        End If
    Next id
    For Each id In bo.Keys
        b = bo(id)
        If Not fo.Exists(id) Then AddBreak ws, r, id, "missing_in_front_office", 0, 1
        If b(2) > 1 Then AddBreak ws, r, id, "duplicate_in_back_office", IIf(fo.Exists(id), 1, 0), b(2)
    Next id

    If r > 1 Then
        ws.Range("A1").CurrentRegion.Sort Key1:=ws.Range("A1"), Order1:=xlAscending, _
            Key2:=ws.Range("B1"), Order2:=xlAscending, Header:=xlYes
    End If
    ws.Columns("A:D").AutoFit
    MsgBox (r - 1) & " breaks between " & fo.Count & " front-office and " & bo.Count & " back-office trades.", _
        vbInformation, "Reconciliation"
End Sub

' Reads a trade CSV into a Dictionary: trade_id -> Array(qty, price, times booked).
' Line Input and Val() are used instead of opening the CSV in Excel, so the result does not
' depend on the regional decimal separator. The first booking of a trade id is kept.
Private Function ReadTrades(path As String) As Object
    Dim d As Object, fileNo As Integer, lineText As String, parts() As String, v As Variant
    Set d = CreateObject("Scripting.Dictionary")
    fileNo = FreeFile
    Open path For Input As #fileNo
    If Not EOF(fileNo) Then Line Input #fileNo, lineText  ' header
    Do While Not EOF(fileNo)
        Line Input #fileNo, lineText
        If Len(lineText) > 0 Then
            parts = Split(lineText, ",")
            If d.Exists(parts(COL_ID)) Then
                v = d(parts(COL_ID))
                v(2) = v(2) + 1
                d(parts(COL_ID)) = v
            Else
                d.Add parts(COL_ID), Array(Val(parts(COL_QTY)), Val(parts(COL_PRICE)), 1)
            End If
        End If
    Loop
    Close #fileNo
    Set ReadTrades = d
End Function

Private Sub AddBreak(ws As Worksheet, ByRef r As Long, id As Variant, kind As String, foValue As Variant, boValue As Variant)
    r = r + 1
    ws.Cells(r, 1).Value = id
    ws.Cells(r, 2).Value = kind
    ws.Cells(r, 3).Value = foValue
    ws.Cells(r, 4).Value = boValue
End Sub
