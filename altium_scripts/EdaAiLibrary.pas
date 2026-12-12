{ SPDX-License-Identifier: Apache-2.0 }
{ Copyright (c) 2026 George Saliba <george.saliba@salitronic.com>                                      }
{ Modified by eda-ai-agent contributors for the Altium-only bridge. }

Procedure SetPadRoundRect(Pad : IPCB_Pad; Pct : Integer);
Begin
    If Pad.Layer = eMultiLayer Then
    Begin
        Pad.TopShape := eRoundedRectangular;
        Pad.SetState_StackShapeOnLayer(eTopLayer, eRoundedRectangular);
        Pad.SetState_StackCRPctOnLayer(eTopLayer, Pct);
        Pad.SetState_StackShapeOnLayer(eMidLayers, eRoundedRectangular);
        Pad.SetState_StackCRPctOnLayer(eMidLayers, Pct);
        Pad.SetState_StackShapeOnLayer(eBottomLayer, eRoundedRectangular);
        Pad.SetState_StackCRPctOnLayer(eBottomLayer, Pct);
    End
    Else
    Begin
        Pad.SetState_StackShapeOnLayer(Pad.Layer, eRoundedRectangular);
        Pad.SetState_StackCRPctOnLayer(Pad.Layer, Pct);
    End;
End;

Function PadPasteFlagSupported(Dummy : Integer) : Boolean;
Var
    Ver : String;
    Major : Integer;
Begin
    Ver := '';
    Try Ver := Client.GetProductVersion; Except Ver := ''; End;
    Major := 0;
    If Pos('.', Ver) > 1 Then Major := StrToIntDef(Copy(Ver, 1, Pos('.', Ver) - 1), 0);
    Result := Major >= 25;
End;

Function PadPasteTopJson(Pad : IPCB_Pad) : String;
Begin
    Result := 'null';
    If Not PadPasteFlagSupported(0) Then Exit;
    Try
        If Pad.GetState_IsTopPasteEnabled Then Result := 'true'
        Else Result := 'false';
    Except
        Result := 'null';
    End;
End;

Function FillMaskProperty(PropName : String) : Boolean;
Begin
    Result := (PropName = 'SolderMaskExpansionMode') Or
        (PropName = 'PasteMaskExpansionMode') Or
        (PropName = 'SolderMaskExpansion') Or (PropName = 'PasteMaskExpansion') Or
        (PropName = 'PasteMaskEnabled');
End;

Function FillMaskOwner(Oid : Integer) : Boolean;
Begin
    Result := (Oid = eFillObject) Or (Oid = eRegionObject);
End;

Function FillMaskIsPaste(PropName : String) : Boolean;
Begin
    Result := (PropName = 'PasteMaskExpansionMode') Or (PropName = 'PasteMaskExpansion') Or
        (PropName = 'PasteMaskEnabled');
End;

Function FillMaskModeOf(Obj : IPCB_Primitive; Paste : Boolean) : Integer;
Var
    Fill : IPCB_Fill;
    Rgn  : IPCB_Region;
Begin
    Result := -1;
    If Obj.ObjectId = eFillObject Then
    Begin
        Fill := Obj;
        If Paste Then Result := Fill.GetState_PasteMaskExpansionMode;
        If Not Paste Then Result := Fill.GetState_SolderMaskExpansionMode;
    End
    Else If Obj.ObjectId = eRegionObject Then
    Begin
        Rgn := Obj;
        If Paste Then Result := Rgn.GetState_PasteMaskExpansionMode;
        If Not Paste Then Result := Rgn.GetState_SolderMaskExpansionMode;
    End;
End;

Function FillMaskValueOf(Obj : IPCB_Primitive; Paste : Boolean) : TCoord;
Var
    Fill : IPCB_Fill;
    Rgn  : IPCB_Region;
Begin
    Result := 0;
    If Obj.ObjectId = eFillObject Then
    Begin
        Fill := Obj;
        If Paste Then Result := Fill.PasteMaskExpansion;
        If Not Paste Then Result := Fill.SolderMaskExpansion;
    End
    Else If Obj.ObjectId = eRegionObject Then
    Begin
        Rgn := Obj;
        If Paste Then Result := Rgn.PasteMaskExpansion;
        If Not Paste Then Result := Rgn.SolderMaskExpansion;
    End;
End;

Function FillMaskPasteOn(Obj : IPCB_Primitive) : Boolean;
Var
    Fill : IPCB_Fill;
    Rgn  : IPCB_Region;
Begin
    Result := False;
    If Obj.ObjectId = eFillObject Then
    Begin
        Fill := Obj;
        Result := Fill.GetState_PasteMaskEnabled;
    End
    Else If Obj.ObjectId = eRegionObject Then
    Begin
        Rgn := Obj;
        Result := Rgn.GetState_PasteMaskEnabled;
    End;
End;

Function FillMaskRead(Obj : IPCB_Primitive; PropName : String) : String;
Var
    Paste : Boolean;
Begin
    Result := '';
    If Not FillMaskOwner(Obj.ObjectId) Then Exit;
    Paste := FillMaskIsPaste(PropName);
    If (PropName = 'SolderMaskExpansionMode') Or (PropName = 'PasteMaskExpansionMode') Then
        Result := IntToStr(FillMaskModeOf(Obj, Paste))
    Else If (PropName = 'SolderMaskExpansion') Or (PropName = 'PasteMaskExpansion') Then
        Result := FloatToJsonStr(CoordToMilsF(FillMaskValueOf(Obj, Paste)))
    Else If PropName = 'PasteMaskEnabled' Then
        Result := BoolToJsonStr(FillMaskPasteOn(Obj));
End;

Function RegionShapeJson(Region : IPCB_Region; Scale : Double; OffX : Double; OffY : Double;
    Var HasArc : Boolean) : String;
Var
    Seg : TPolySegment;
    I, N, Ix, Iy : Integer;
    Cx, Cy, Rad, A1, A2, Sweep, D1, D2, ToRad : Double;
    S : String;
Begin
    Result := '';
    HasArc := False;
    N := 0;
    Try N := Region.ShapeSegmentCount; Except N := 0; End;
    If N <= 0 Then Exit;
    ToRad := 3.14159265358979 / 180.0;
    S := '';
    Try
        For I := 0 To N - 1 Do
        Begin
            Seg := Region.ShapeSegments(I);
            Ix := Seg.vx;
            Iy := Seg.vy;
            Sweep := 0;
            If Seg.Kind <> ePolySegmentLine Then
            Begin
                HasArc := True;
                Cx := Seg.cx * 1.0;
                Cy := Seg.cy * 1.0;
                Rad := Seg.Radius * 1.0;
                A1 := Seg.Angle1;
                A2 := Seg.Angle2;
                Sweep := A2 - A1;
                While Sweep <= 0 Do Sweep := Sweep + 360.0;
                While Sweep > 360.0 Do Sweep := Sweep - 360.0;
                { The vertex is the arc's START: at Angle1 when it runs     }
                { counter-clockwise, at Angle2 when it runs clockwise.      }
                D1 := (Ix - (Cx + Rad * Cos(A1 * ToRad))) * (Ix - (Cx + Rad * Cos(A1 * ToRad)))
                    + (Iy - (Cy + Rad * Sin(A1 * ToRad))) * (Iy - (Cy + Rad * Sin(A1 * ToRad)));
                D2 := (Ix - (Cx + Rad * Cos(A2 * ToRad))) * (Ix - (Cx + Rad * Cos(A2 * ToRad)))
                    + (Iy - (Cy + Rad * Sin(A2 * ToRad))) * (Iy - (Cy + Rad * Sin(A2 * ToRad)));
                If D2 < D1 Then Sweep := -Sweep;
            End;
            If S <> '' Then S := S + ',';
            S := S + '[' + FloatToJsonStr((Ix - OffX) / Scale) + ','
                + FloatToJsonStr((Iy - OffY) / Scale) + ',' + FloatToJsonStr(Sweep) + ']';
        End;
    Except
        HasArc := False;
        Exit;
    End;
    Result := '[' + S + ']';
End;

Function PadHoleKind(Pad : IPCB_Pad) : String;
Begin
    Result := 'round';
    Try
        If Pad.HoleType = eSlotHole Then Result := 'slot'
        Else If Pad.HoleType = eSquareHole Then Result := 'square';
    Except End;
End;

Function PcbCheckIsCopper(Prim : IPCB_Primitive) : Boolean;
Var
    L : Integer;
Begin
    Result := False;
    Try If Prim.IsKeepout Then Exit; Except End;
    If Prim.ObjectId = eTextObject Then Exit;
    If Prim.ObjectId = eViaObject Then Begin Result := True; Exit; End;
    L := Prim.Layer;
    Result := (L = eMultiLayer) Or ILayer.IsSignalLayer(L);
End;

Function PcbCheckSpansLayers(Prim : IPCB_Primitive) : Boolean;
Begin
    Result := (Prim.ObjectId = eViaObject) Or (Prim.Layer = eMultiLayer);
End;
