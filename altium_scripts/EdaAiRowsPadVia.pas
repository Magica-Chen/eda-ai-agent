{ SPDX-License-Identifier: Apache-2.0 }
{ Copyright (c) 2026 George Saliba <george.saliba@salitronic.com>       }
{ Copyright (c) 2026 Vincent Himpe <vincent.himpe@gmail.com>            }
{ Modified by eda-ai-agent contributors for the Altium-only bridge. }

Function RowsPVViaFields(Dummy : Integer) : String;
Begin
    Result := '|x:l:r|y:l:r|hole:l:w|size:l:w|stack_mode:s:w|size_mid:l:w'
        + '|size_bottom:l:w|low_layer:s:r|high_layer:s:r'
        + '|mask_top:l:w|mask_bottom:l:w|mask_separate:b:w|mask_manual:b:w'
        + '|mask_from_hole_edge:b:w|tenting_top:b:w|tenting_bottom:b:w'
        + '|testpoint_top:b:r|testpoint_bottom:b:r|assy_testpoint_top:b:r'
        + '|assy_testpoint_bottom:b:r|structure_type:i:w|structure:s:r|net:s:r|selected:b:r';
End;

Function RowsPVPadFields(Moveable : String) : String;
Begin
    Result := '|name:s:' + Moveable + '|layer:s:r|x:l:' + Moveable + '|y:l:' + Moveable
        + '|rotation:a:w|x_size:l:w|y_size:l:w|bottom_x_size:l:w|bottom_y_size:l:w'
        + '|shape:s:w|corner_radius_pct:i:w|stack_mode:s:w'
        + '|hole:l:w|hole_type:s:w|hole_width:l:w|hole_rotation:a:w|plated:b:w'
        + '|mask_top:l:w|mask_bottom:l:w|mask_separate:b:w|mask_manual:b:w'
        + '|mask_from_hole_edge:b:w|paste:l:w|paste_manual:b:w|paste_top_enabled:b:w'
        + '|testpoint_top:b:r|testpoint_bottom:b:r|assy_testpoint_top:b:r'
        + '|assy_testpoint_bottom:b:r|net:s:r|selected:b:r';
End;

Function RowsPcbViaSpec(Dummy : Integer) : String;
Begin
    Result := 'id:s:r|owner:s:r|designator:s:r|pattern:s:r' + RowsPVViaFields(0);
End;

Function RowsPcbPadSpec(Dummy : Integer) : String;
Begin
    Result := 'id:s:r|owner:s:r|designator:s:r|pattern:s:r' + RowsPVPadFields('r');
End;

Function RowsPVOneOf(Value : String; List : String) : Boolean;
Begin
    Result := (Trim(Value) <> '') And (Pos('|' + LowerCase(Trim(Value)) + '|', List) > 0);
End;

Function RowsPVInCsv(List : String; Item : String) : Boolean;
Var
    Rest, Part : String;
    P : Integer;
Begin
    Result := False;
    If Trim(Item) = '' Then Exit;
    Rest := List;
    While Rest <> '' Do
    Begin
        P := Pos(',', Rest);
        If P = 0 Then
        Begin
            Part := Rest;
            Rest := '';
        End
        Else
        Begin
            Part := Copy(Rest, 1, P - 1);
            Rest := Copy(Rest, P + 1, Length(Rest));
        End;
        If UpperCase(Trim(Part)) = UpperCase(Trim(Item)) Then
        Begin
            Result := True;
            Exit;
        End;
    End;
End;

Function RowsPVParseBounds(S : String; Var X1 : Integer; Var Y1 : Integer;
    Var X2 : Integer; Var Y2 : Integer) : Boolean;
Var
    Rest, Part : String;
    P, N : Integer;
    V0, V1, V2, V3, F, T : Integer;
Begin
    Result := False;
    Rest := Trim(S);
    N := 0;
    While (Rest <> '') And (N < 5) Do
    Begin
        P := Pos(',', Rest);
        If P = 0 Then
        Begin
            Part := Rest;
            Rest := '';
        End
        Else
        Begin
            Part := Copy(Rest, 1, P - 1);
            Rest := Copy(Rest, P + 1, Length(Rest));
        End;
        If Not RowsIntStr(Trim(Part)) Then Exit;
        F := StrToInt(Trim(Part));
        If N = 0 Then V0 := F
        Else If N = 1 Then V1 := F
        Else If N = 2 Then V2 := F
        Else If N = 3 Then V3 := F;
        Inc(N);
    End;
    If N <> 4 Then Exit;
    X1 := V0;  Y1 := V1;  X2 := V2;  Y2 := V3;
    If X1 > X2 Then Begin T := X1; X1 := X2; X2 := T; End;
    If Y1 > Y2 Then Begin T := Y1; Y1 := Y2; Y2 := T; End;
    Result := True;
End;

Function RowsPVNetName(Prim : IPCB_Primitive) : String;
Var
    Net : IPCB_Net;
Begin
    Result := '';
    Try
        Net := Prim.Net;
        If Net <> Nil Then Result := Net.Name;
    Except
        Result := '';
    End;
End;

Function RowsPVViaMask(Via : IPCB_Via; Field : String; Units : String) : String;
Var
    AsPad : IPCB_Pad;
    Cache : TPadCache;
Begin
    Result := '';
    Try
        AsPad := Via;
        Cache := AsPad.GetState_Cache;
        If Field = 'mask_top' Then Result := RowsLen(Cache.SolderMaskExpansion, Units)
        Else If Field = 'mask_bottom' Then Result := RowsLen(Cache.SolderMaskBottomExpansion, Units)
        Else If Field = 'mask_separate' Then Result := BoolToJsonStr(Cache.UseSeparateExpansions)
        Else If Field = 'mask_manual' Then
            Result := BoolToJsonStr(Cache.SolderMaskExpansionValid = eCacheManual);
    Except
        Result := '';
    End;
End;

Function RowsPVViaMid(Via : IPCB_Via; Units : String) : String;
Var
    Mid : Integer;
Begin
    Result := '';
    Try
        Mid := Via.SizeOnLayer(eMidLayers);
        If (Mid = 0) And (Via.Mode = ePadMode_LocalStack) Then Result := ''
        Else Result := RowsLen(Mid, Units);
    Except
        Result := '';
    End;
End;

Function RowsPVViaStructure(Via : IPCB_Via; Name : Boolean) : String;
Var
    N : Integer;
Begin
    Result := '';
    N := ViaStructureOf(Via);
    If N < 0 Then Exit;
    If Name Then Result := ViaStructureName(N)
    Else Result := IntToStr(N);
End;

Function RowsPVViaGet(Via : IPCB_Via; Field : String; XOrg : Integer; YOrg : Integer;
    Units : String) : String;
Var
    V : String;
Begin
    V := '';
    Try
        Case Field Of
            'x':                     V := RowsLen(Via.X - XOrg, Units);
            'y':                     V := RowsLen(Via.Y - YOrg, Units);
            'hole':                  V := RowsLen(Via.HoleSize, Units);
            'size':                  V := RowsLen(Via.SizeOnLayer(eTopLayer), Units);
            'size_mid':              V := RowsPVViaMid(Via, Units);
            'size_bottom':           V := RowsLen(Via.SizeOnLayer(eBottomLayer), Units);
            'stack_mode':            V := PCBStackName(Via.Mode);
            'low_layer':             V := LayerDisplayName(Via.LowLayer);
            'high_layer':            V := LayerDisplayName(Via.HighLayer);
            'mask_top':              V := RowsPVViaMask(Via, Field, Units);
            'mask_bottom':           V := RowsPVViaMask(Via, Field, Units);
            'mask_separate':         V := RowsPVViaMask(Via, Field, Units);
            'mask_manual':           V := RowsPVViaMask(Via, Field, Units);
            'mask_from_hole_edge':   V := BoolToJsonStr(Via.SolderMaskExpansionFromHoleEdge);
            'tenting_top':           V := BoolToJsonStr(Via.IsTenting_Top);
            'tenting_bottom':        V := BoolToJsonStr(Via.IsTenting_Bottom);
            'testpoint_top':         V := BoolToJsonStr(Via.IsTestpoint_Top);
            'testpoint_bottom':      V := BoolToJsonStr(Via.IsTestpoint_Bottom);
            'assy_testpoint_top':    V := BoolToJsonStr(Via.IsAssyTestpoint_Top);
            'assy_testpoint_bottom': V := BoolToJsonStr(Via.IsAssyTestpoint_Bottom);
            'structure_type':        V := RowsPVViaStructure(Via, False);
            'structure':             V := RowsPVViaStructure(Via, True);
        End;
    Except
        V := '';
    End;
    Result := V;
End;

Function RowsPVPadCache(Pad : IPCB_Pad; Field : String; Units : String) : String;
Var
    Cache : TPadCache;
Begin
    Result := '';
    Try
        Cache := Pad.GetState_Cache;
        If Field = 'mask_top' Then Result := RowsLen(Cache.SolderMaskExpansion, Units)
        Else If Field = 'mask_bottom' Then Result := RowsLen(Cache.SolderMaskBottomExpansion, Units)
        Else If Field = 'mask_separate' Then Result := BoolToJsonStr(Cache.UseSeparateExpansions)
        Else If Field = 'mask_manual' Then
            Result := BoolToJsonStr(Cache.SolderMaskExpansionValid = eCacheManual)
        Else If Field = 'paste' Then Result := RowsLen(Cache.PasteMaskExpansion, Units)
        Else If Field = 'paste_manual' Then
            Result := BoolToJsonStr(Cache.PasteMaskExpansionValid = eCacheManual);
    Except
        Result := '';
    End;
End;

Function RowsPVPadShape(Pad : IPCB_Pad) : String;
Var
    Sh : Integer;
Begin
    Result := 'round';
    Try
        { read once: each Pad.TopShape is a call into Altium (the stage   }
        { profile of 2026-11-11 had shape among the dearest fields)       }
        Sh := Pad.TopShape;
        If Sh = eRectangular Then Result := 'rectangular'
        Else If Sh = eOctagonal Then Result := 'octagonal'
        Else If Sh = eRoundedRectangular Then Result := 'roundrect'
        Else If ShapeIsCustom(Sh) Then Result := 'custom';
    Except
        Result := '';
    End;
End;

Function RowsPVPadCorner(Pad : IPCB_Pad) : String;
Var
    Pct : Integer;
Begin
    Result := '0';
    Try
        If Pad.TopShape <> eRoundedRectangular Then Exit;
        Pct := Pad.CRPercentage[eTopLayer];
        Result := IntToStr(Pct);
    Except
        Result := '';
    End;
End;

Function RowsPVPadPasteFlag(Pad : IPCB_Pad) : String;
Begin
    Result := PadPasteTopJson(Pad);
    If Result = 'null' Then Result := '';
End;

Function RowsPVPadGet(Pad : IPCB_Pad; Field : String; XOrg : Integer; YOrg : Integer;
    Units : String) : String;
Var
    V : String;
Begin
    V := '';
    Try
        Case Field Of
            'name':                  V := Pad.Name;
            'layer':                 V := LayerDisplayName(Pad.Layer);
            'x':                     V := RowsLen(Pad.X - XOrg, Units);
            'y':                     V := RowsLen(Pad.Y - YOrg, Units);
            'rotation':              V := IntToStr(Round(Pad.Rotation * 10000.0));
            'x_size':                V := RowsLen(Pad.TopXSize, Units);
            'y_size':                V := RowsLen(Pad.TopYSize, Units);
            'bottom_x_size':         V := RowsLen(Pad.BotXSize, Units);
            'bottom_y_size':         V := RowsLen(Pad.BotYSize, Units);
            'shape':                 V := RowsPVPadShape(Pad);
            'corner_radius_pct':     V := RowsPVPadCorner(Pad);
            'stack_mode':            V := PCBStackName(Pad.Mode);
            'hole':                  V := RowsLen(Pad.HoleSize, Units);
            'hole_type':             V := PadHoleKind(Pad);
            'hole_width':            V := RowsLen(Pad.HoleWidth, Units);
            'hole_rotation':         V := IntToStr(Round(Pad.HoleRotation * 10000.0));
            'plated':                V := BoolToJsonStr(Pad.Plated);
            'mask_top':              V := RowsPVPadCache(Pad, Field, Units);
            'mask_bottom':           V := RowsPVPadCache(Pad, Field, Units);
            'mask_separate':         V := RowsPVPadCache(Pad, Field, Units);
            'mask_manual':           V := RowsPVPadCache(Pad, Field, Units);
            'paste':                 V := RowsPVPadCache(Pad, Field, Units);
            'paste_manual':          V := RowsPVPadCache(Pad, Field, Units);
            'mask_from_hole_edge':   V := BoolToJsonStr(Pad.SolderMaskExpansionFromHoleEdge);
            'paste_top_enabled':     V := RowsPVPadPasteFlag(Pad);
            'testpoint_top':         V := BoolToJsonStr(Pad.IsTestpoint_Top);
            'testpoint_bottom':      V := BoolToJsonStr(Pad.IsTestpoint_Bottom);
            'assy_testpoint_top':    V := BoolToJsonStr(Pad.IsAssyTestpoint_Top);
            'assy_testpoint_bottom': V := BoolToJsonStr(Pad.IsAssyTestpoint_Bottom);
        End;
    Except
        V := '';
    End;
    Result := V;
End;

Function RowsPVGet(Prim : IPCB_Primitive; IsVia : Boolean; Field : String;
    CtxA : String; CtxB : String; CtxC : String; XOrg : Integer; YOrg : Integer;
    Units : String) : String;
Var
    V : String;
    Via : IPCB_Via;
    Pad : IPCB_Pad;
Begin
    V := '';
    Try
        Case Field Of
            'id':          V := IntToStr(Prim.I_ObjectAddress);
            'footprint':   V := CtxA;
            'owner':       V := CtxA;
            'description': V := CtxB;
            'designator':  V := CtxB;
            'pattern':     V := CtxC;
            'net':         V := RowsPVNetName(Prim);
            'selected':    V := BoolToJsonStr(Prim.Selected);
        Else
            Begin
                If IsVia Then
                Begin
                    Via := Prim;
                    V := RowsPVViaGet(Via, Field, XOrg, YOrg, Units);
                End
                Else
                Begin
                    Pad := Prim;
                    V := RowsPVPadGet(Pad, Field, XOrg, YOrg, Units);
                End;
            End;
        End;
    Except
        V := '';
    End;
    Result := V;
End;

Function RowsPVViaGeomProblem(Via : IPCB_Via; HoleS : String; SizeS : String;
    Units : String) : String;
Var
    H, S : Integer;
Begin
    Result := '';
    If (HoleS = '') And (SizeS = '') Then Exit;
    Try
        H := Via.HoleSize;
        S := Via.SizeOnLayer(eTopLayer);
    Except
        Result := 'its hole and size cannot be read';
        Exit;
    End;
    If HoleS <> '' Then H := RowsCoord(HoleS, Units);
    If SizeS <> '' Then S := RowsCoord(SizeS, Units);
    If H >= S Then
        Result := 'hole ' + RowsLen(H, Units) + ' would not fit inside size '
            + RowsLen(S, Units) + ' (no annular ring)';
End;

Function RowsPVViaApply(Via : IPCB_Via; Keys : TStringList; Vals : TStringList;
    S : Integer; E : Integer; Keep : String; Units : String; Addr : String;
    Var Notes : String; Robots : Boolean) : Boolean;
Var
    HoleS, SizeS, MidS, BotS, StackS, TTop, TBot, Edge, MaskS, MaskBotS, SepS, ManS : String;
    TypeS : String;
    AsPad : IPCB_Pad;
    Cache : TPadCache;
    HoleC, SizeC, F : Integer;
    V : String;
    Ok, HoleFirst : Boolean;
Begin
    { Every field of the row in ONE pass (see RowsPVPadApply). }
    HoleS := '';  SizeS := '';  MidS := '';  BotS := '';  StackS := '';  TTop := '';
    TBot := '';  Edge := '';  MaskS := '';  MaskBotS := '';  SepS := '';  ManS := '';
    TypeS := '';
    For F := S To E - 1 Do
    Begin
        If (Keep <> '') And (Copy(Keep, F - S + 1, 1) <> '1') Then Continue;
        V := Vals.Strings[F];
        Case Keys.Strings[F] Of
            'hole':                HoleS := V;
            'size':                SizeS := V;
            'size_mid':            MidS := V;
            'size_bottom':         BotS := V;
            'stack_mode':          StackS := LowerCase(V);
            'tenting_top':         TTop := LowerCase(V);
            'tenting_bottom':      TBot := LowerCase(V);
            'mask_from_hole_edge': Edge := LowerCase(V);
            'mask_top':            MaskS := V;
            'mask_bottom':         MaskBotS := V;
            'mask_separate':       SepS := LowerCase(V);
            'mask_manual':         ManS := LowerCase(V);
            'structure_type':      TypeS := V;
        End;
    End;
    Ok := True;
    If Robots Then
    Try
        PCBServer.SendMessageToRobots(Via.I_ObjectAddress, c_Broadcast,
            PCBM_BeginModify, c_NoEventData);
    Except End;

    { 1. Stack mode, asked for or implied by a middle or bottom size. }
    If StackS = 'simple' Then
    Begin
        Try Via.Mode := ePadMode_Simple; Except Ok := False; End;
    End
    Else If (StackS = 'top-middle-bottom') Or (MidS <> '') Or (BotS <> '') Then
    Begin
        Try
            If (StackS = 'top-middle-bottom') Or (Via.Mode = ePadMode_Simple) Then
                Via.Mode := ePadMode_LocalStack;
        Except Ok := False; End;
    End;

    { 2. Drill and top size, in the order that never leaves the hole as   }
    { large as the pad on the way (SetViaGeometry, EdaAiPCBGeneric.pas).       }
    HoleC := 0;
    SizeC := 0;
    If HoleS <> '' Then HoleC := RowsCoord(HoleS, Units);
    If SizeS <> '' Then SizeC := RowsCoord(SizeS, Units);
    HoleFirst := True;
    If HoleS <> '' Then
        Try HoleFirst := HoleC < Via.SizeOnLayer(eTopLayer); Except HoleFirst := True; End;
    If HoleFirst And (HoleS <> '') Then
        Try Via.HoleSize := HoleC; Except Ok := False; End;
    If SizeS <> '' Then
    Begin
        Try
            If Via.Mode = ePadMode_Simple Then Via.Size := SizeC
            Else Via.SizeOnLayer(eTopLayer) := SizeC;
        Except Ok := False; End;
    End;
    If (Not HoleFirst) And (HoleS <> '') Then
        Try Via.HoleSize := HoleC; Except Ok := False; End;

    { 3. Per-layer sizes. A middle size cannot always be read back. }
    If MidS <> '' Then
        Try Via.SizeOnLayer(eMidLayers) := RowsCoord(MidS, Units); Except Ok := False; End;
    If BotS <> '' Then
        Try Via.SizeOnLayer(eBottomLayer) := RowsCoord(BotS, Units); Except Ok := False; End;

    { 3b. The IPC-4761 type, before tenting and the mask, so the ones given }
    { in this row are what the via keeps. rows.py checked it is 0 .. 12.   }
    If TypeS <> '' Then
        If ViaStructureCode(TypeS) < 0 Then Ok := False
        Else If Not ViaStructureSet(Via, ViaStructureCode(TypeS)) Then Ok := False;

    { 4. Tenting, on a manual mask. }
    If (TTop <> '') Or (TBot <> '') Then
    Begin
        Try
            AsPad := Via;
            Cache := AsPad.GetState_Cache;
            If Cache.SolderMaskExpansionValid <> eCacheManual Then
            Begin
                Cache.SolderMaskExpansionValid := eCacheManual;
                AsPad.SetState_Cache := Cache;
                Notes := Notes + 'row ' + Addr + ': a rule-driven mask was made manual at '
                    + 'its present value so the tenting would hold;';
            End;
        Except Ok := False; End;
        If TTop <> '' Then
            Try Via.SetState_IsTenting_Top(TTop = 'true'); Except Ok := False; End;
        If TBot <> '' Then
            Try Via.SetState_IsTenting_Bottom(TBot = 'true'); Except Ok := False; End;
    End;

    { 5. Mask from the hole edge, before the value whose meaning it changes. }
    If Edge <> '' Then
        Try Via.SolderMaskExpansionFromHoleEdge := (Edge = 'true'); Except Ok := False; End;

    { 6. The mask: source, then the values; a top value given alone goes to }
    { both sides (as set_via_properties does, issue #61).                  }
    If (MaskS <> '') Or (MaskBotS <> '') Or (SepS <> '') Or (ManS <> '') Then
    Begin
        Try
            AsPad := Via;
            Cache := AsPad.GetState_Cache;
            If ManS = 'true' Then Cache.SolderMaskExpansionValid := eCacheManual
            Else If ManS = 'false' Then Cache.SolderMaskExpansionValid := eCacheInvalid;
            If MaskS <> '' Then
            Begin
                Cache.SolderMaskExpansionValid := eCacheManual;
                Cache.SolderMaskExpansion := RowsCoord(MaskS, Units);
                If MaskBotS = '' Then
                    Cache.SolderMaskBottomExpansion := Cache.SolderMaskExpansion;
            End;
            If MaskBotS <> '' Then
            Begin
                Cache.SolderMaskExpansionValid := eCacheManual;
                Cache.SolderMaskBottomExpansion := RowsCoord(MaskBotS, Units);
            End;
            If SepS <> '' Then Cache.UseSeparateExpansions := (SepS = 'true');
            AsPad.SetState_Cache := Cache;
        Except Ok := False; End;
    End;

    If Robots Then
    Try
        PCBServer.SendMessageToRobots(Via.I_ObjectAddress, c_Broadcast,
            PCBM_EndModify, c_NoEventData);
    Except End;
    { No redraw per object: the writer refreshes the view once when it is  }
    { done (ViewManager_FullUpdate).                                         }
    Result := Ok;
End;

Function RowsPVPadApply(Pad : IPCB_Pad; Keys : TStringList; Vals : TStringList;
    S : Integer; E : Integer; Keep : String; XOrg : Integer; YOrg : Integer;
    MayMove : Boolean; Var Notes : String; Robots : Boolean) : Boolean;
Var
    Shape, Corner, Stack, Name, XS, YS, HoleType, Plated, Edge, MaskMan, PasteMan : String;
    XSize, YSize, BXSize, BYSize, Rot, Hole, HoleW, HoleRot, PasteFlag : String;
    MaskT, MaskB, Paste, Sep, AllCorner, AllMaskB, Key, V : String;
    CornerPct, F : Integer;
    Cache : TPadCache;
    Ok : Boolean;
Begin
    { Every field of the row in ONE pass (RowsFlatKept per field walked   }
    { the row 24 times a pad). A field Keep leaves out is not written;     }
    { the corner and the bottom mask count as given whether kept or not.  }
    Shape := '';  Corner := '';  Stack := '';  Name := '';  XS := '';  YS := '';
    XSize := '';  YSize := '';  BXSize := '';  BYSize := '';  Rot := '';
    HoleType := '';  Hole := '';  HoleW := '';  HoleRot := '';  Plated := '';
    PasteFlag := '';  Edge := '';  MaskMan := '';  PasteMan := '';  MaskT := '';
    MaskB := '';  Paste := '';  Sep := '';  AllCorner := '';  AllMaskB := '';
    For F := S To E - 1 Do
    Begin
        Key := Keys.Strings[F];
        V := Vals.Strings[F];
        If Key = 'corner_radius_pct' Then AllCorner := V
        Else If Key = 'mask_bottom' Then AllMaskB := V;
        If (Keep <> '') And (Copy(Keep, F - S + 1, 1) <> '1') Then Continue;
        Case Key Of
            'shape':               Shape := LowerCase(V);
            'corner_radius_pct':   Corner := V;
            'stack_mode':          Stack := LowerCase(V);
            'name':                Name := V;
            'x':                   XS := V;
            'y':                   YS := V;
            'x_size':              XSize := V;
            'y_size':              YSize := V;
            'bottom_x_size':       BXSize := V;
            'bottom_y_size':       BYSize := V;
            'rotation':            Rot := V;
            'hole_type':           HoleType := LowerCase(V);
            'hole':                Hole := V;
            'hole_width':          HoleW := V;
            'hole_rotation':       HoleRot := V;
            'plated':              Plated := LowerCase(V);
            'paste_top_enabled':   PasteFlag := LowerCase(V);
            'mask_from_hole_edge': Edge := LowerCase(V);
            'mask_manual':         MaskMan := LowerCase(V);
            'paste_manual':        PasteMan := LowerCase(V);
            'mask_top':            MaskT := V;
            'mask_bottom':         MaskB := V;
            'paste':               Paste := V;
            'mask_separate':       Sep := LowerCase(V);
        End;
    End;
    { The corner a roundrect write uses: the row's, written or not, else 25. }
    CornerPct := 25;
    If AllCorner <> '' Then CornerPct := RowsIntOf(AllCorner);
    Ok := True;
    If Robots Then
    Try
        PCBServer.SendMessageToRobots(Pad.I_ObjectAddress,
            c_Broadcast, PCBM_BeginModify, c_NoEventData);
    Except End;

    { The stack first: its sizes have nowhere to go before. }
    If Stack = 'simple' Then
    Begin
        Try
            Pad.Mode := ePadMode_Simple;
            If Pad.Mode <> ePadMode_Simple Then Ok := False;
        Except Ok := False; End;
    End
    Else If (Stack = 'top-middle-bottom') Or (BXSize <> '') Or (BYSize <> '') Then
    Begin
        Try
            If Pad.Mode = ePadMode_Simple Then Pad.Mode := ePadMode_LocalStack;
            If Pad.Mode = ePadMode_Simple Then Ok := False;
        Except Ok := False; End;
    End;

    If XSize <> '' Then Try Pad.TopXSize := RowsIntOf(XSize); Except Ok := False; End;
    If YSize <> '' Then Try Pad.TopYSize := RowsIntOf(YSize); Except Ok := False; End;
    If BXSize <> '' Then Try Pad.BotXSize := RowsIntOf(BXSize); Except Ok := False; End;
    If BYSize <> '' Then Try Pad.BotYSize := RowsIntOf(BYSize); Except Ok := False; End;
    If (Shape = 'roundrect') Or ((Shape = '') And (Corner <> '')) Then
    Begin
        { The per-layer route the pad creators use: TopShape alone left a  }
        { through-hole pad round, corner 0.                               }
        Try
            SetPadRoundRect(Pad, CornerPct);
            If (Pad.Layer <> eBottomLayer) And (Pad.TopShape <> eRoundedRectangular) Then
                Ok := False;
        Except Ok := False; End;
    End
    Else If Shape <> '' Then
    Begin
        Try
            If Shape = 'rectangular' Then Pad.TopShape := eRectangular
            Else If Shape = 'octagonal' Then Pad.TopShape := eOctagonal
            Else Pad.TopShape := eRounded;
        Except Ok := False; End;
    End;
    If Rot <> '' Then Try Pad.Rotation := RowsAngleDeg(Rot); Except Ok := False; End;
    { x and y are from the footprint origin. }
    If ((XS <> '') Or (YS <> '')) And MayMove Then
    Begin
        Try
            If XS <> '' Then Pad.X := XOrg + RowsIntOf(XS);
            If YS <> '' Then Pad.Y := YOrg + RowsIntOf(YS);
        Except Ok := False; End;
    End;
    If Name <> '' Then
    Begin
        Try
            Pad.Name := Name;
            If Pad.Name <> Name Then Ok := False;
        Except Ok := False; End;
    End;
    If HoleType <> '' Then
    Begin
        Try
            If HoleType = 'slot' Then Pad.HoleType := eSlotHole
            Else If HoleType = 'square' Then Pad.HoleType := eSquareHole
            Else Pad.HoleType := eRoundHole;
        Except Ok := False; End;
    End;
    If Hole <> '' Then Try Pad.HoleSize := RowsIntOf(Hole); Except Ok := False; End;
    If HoleW <> '' Then
    Begin
        Try
            Pad.HoleType := eSlotHole;
            Pad.HoleWidth := RowsIntOf(HoleW);
        Except Ok := False; End;
    End;
    If HoleRot <> '' Then
        Try Pad.HoleRotation := RowsAngleDeg(HoleRot); Except Ok := False; End;
    If Plated <> '' Then
        Try Pad.Plated := (Plated = 'true'); Except Ok := False; End;

    { The top paste opening's on / off flag (issue #80), on its own. It    }
    { holds only on a manual paste expansion (AD 26.11): a rule-driven one }
    { is made manual first, at the value it holds.                         }
    If (PasteFlag = 'true') Or (PasteFlag = 'false') Then
    Begin
        If Not PadPasteFlagSupported(0) Then
        Begin
            Ok := False;
            If Pos('paste flag', Notes) = 0 Then
                Notes := Notes + 'paste flag: the pad paste on/off flag needs '
                    + 'Altium Designer 25 or later; it was not changed;';
        End
        Else
        Begin
            Try
                Cache := Pad.GetState_Cache;
                If Cache.PasteMaskExpansionValid <> eCacheManual Then
                Begin
                    Cache.PasteMaskExpansionValid := eCacheManual;
                    Pad.SetState_Cache := Cache;
                    If Pos('paste manual', Notes) = 0 Then
                        Notes := Notes + 'paste manual: a rule-driven paste expansion '
                            + 'was made manual at its current value so the paste '
                            + 'flag would hold;';
                End;
            Except Ok := False; End;
            Try
                Pad.SetState_IsTopPasteEnabled(PasteFlag = 'true');
                If Pad.GetState_IsTopPasteEnabled <> (PasteFlag = 'true') Then Ok := False;
            Except Ok := False; End;
        End;
    End;

    { From the hole edge: before the mask value whose meaning it changes. }
    If (Edge = 'true') Or (Edge = 'false') Then
    Begin
        Try
            Pad.SolderMaskExpansionFromHoleEdge := (Edge = 'true');
            If Pad.SolderMaskExpansionFromHoleEdge <> (Edge = 'true') Then Ok := False;
        Except Ok := False; End;
    End;

    If (Paste <> '') Or (MaskT <> '') Or (MaskB <> '') Or (Sep <> '')
        Or (MaskMan <> '') Or (PasteMan <> '') Then
    Begin
        Try
            Cache := Pad.GetState_Cache;
            { The source before any value: a value written while the rule }
            { governs is ignored.                                          }
            If MaskMan = 'true' Then Cache.SolderMaskExpansionValid := eCacheManual
            Else If MaskMan = 'false' Then Cache.SolderMaskExpansionValid := eCacheInvalid;
            If PasteMan = 'true' Then Cache.PasteMaskExpansionValid := eCacheManual
            Else If PasteMan = 'false' Then Cache.PasteMaskExpansionValid := eCacheInvalid;
            If Paste <> '' Then
            Begin
                Cache.PasteMaskExpansionValid := eCacheManual;
                Cache.PasteMaskExpansion := RowsIntOf(Paste);
            End;
            { SolderMaskExpansion is the top value once the sides are       }
            { separate; the bottom follows the top unless the ROW names a   }
            { bottom of its own (written now or already right).             }
            If MaskT <> '' Then
            Begin
                Cache.SolderMaskExpansionValid := eCacheManual;
                Cache.SolderMaskExpansion := RowsIntOf(MaskT);
                If AllMaskB = '' Then
                    Cache.SolderMaskBottomExpansion := Cache.SolderMaskExpansion;
            End;
            If MaskB <> '' Then
            Begin
                Cache.SolderMaskExpansionValid := eCacheManual;
                Cache.SolderMaskBottomExpansion := RowsIntOf(MaskB);
                Cache.UseSeparateExpansions := True;
            End;
            If Sep <> '' Then Cache.UseSeparateExpansions := (Sep = 'true');
            Pad.SetState_Cache := Cache;
            Cache := Pad.GetState_Cache;
            If (MaskMan = 'true') And (Cache.SolderMaskExpansionValid <> eCacheManual) Then Ok := False;
            If (MaskMan = 'false') And (Cache.SolderMaskExpansionValid = eCacheManual) Then Ok := False;
            If (PasteMan = 'true') And (Cache.PasteMaskExpansionValid <> eCacheManual) Then Ok := False;
            If (PasteMan = 'false') And (Cache.PasteMaskExpansionValid = eCacheManual) Then Ok := False;
        Except Ok := False; End;
    End;

    If Robots Then
    Try
        PCBServer.SendMessageToRobots(Pad.I_ObjectAddress,
            c_Broadcast, PCBM_EndModify, c_NoEventData);
    Except End;
    { No redraw per object: the writer refreshes the view once when it is  }
    { done (ViewManager_FullUpdate).                                         }

    If ((XSize <> '') Or (YSize <> '')) And (Pad.Mode <> ePadMode_Simple)
        And (Pos('stack', Notes) = 0) Then
        Notes := Notes + 'a pad with a per-layer stack had only its top size written;';
    Result := Ok;
End;

Function RowsPVApply(Prim : IPCB_Primitive; IsVia : Boolean; Keys : TStringList;
    Vals : TStringList; S : Integer; E : Integer; Keep : String; XOrg : Integer;
    YOrg : Integer; Units : String; MayMove : Boolean; Addr : String;
    Var Notes : String; Robots : Boolean) : Boolean;
Var
    Via : IPCB_Via;
    Pad : IPCB_Pad;
Begin
    Result := False;
    Try
        If IsVia Then
        Begin
            Via := Prim;
            Result := RowsPVViaApply(Via, Keys, Vals, S, E, Keep, Units, Addr, Notes, Robots);
        End
        Else
        Begin
            Pad := Prim;
            Result := RowsPVPadApply(Pad, Keys, Vals, S, E, Keep, XOrg, YOrg,
                MayMove, Notes, Robots);
        End;
    Except
        Result := False;
    End;
End;

Function RowsPVReadBackSame(Key : String; FieldType : String; Have : String;
    Want : String) : Boolean;
Begin
    If Key = 'name' Then
        Result := Have = Want
    Else If (FieldType = 's') Or (FieldType = 'b') Then
        Result := UpperCase(Have) = UpperCase(Want)
    Else
        Result := Have = Want;
End;

Function RowsPVCheck(Prim : IPCB_Primitive; IsVia : Boolean; Keys : TStringList;
    Vals : TStringList; Types : TStringList; S : Integer; E : Integer; CtxA : String;
    CtxB : String; CtxC : String; XOrg : Integer; YOrg : Integer; Units : String;
    Addr : String; Var Rec : String; Var Notes : String) : Boolean;
Var
    F : Integer;
    Key, Value, Have, FieldType : String;
    Eq : Boolean;
    Via : IPCB_Via;
    Pad : IPCB_Pad;
Begin
    Result := True;
    If IsVia Then Via := Prim Else Pad := Prim;
    For F := S To E - 1 Do
    Begin
        Key := Keys.Strings[F];
        If (Key = 'id') Or (Copy(Key, 1, 1) = '?') Then Continue;
        Value := Vals.Strings[F];
        FieldType := Types.Strings[F];
        { Only own fields are writable: read one dispatch deep (the generic  }
        { RowsPVGet and RowsCondHolds cost a few hundred us a field).       }
        If IsVia Then Have := RowsPVViaGet(Via, Key, XOrg, YOrg, Units)
        Else Have := RowsPVPadGet(Pad, Key, XOrg, YOrg, Units);
        Eq := RowsPVReadBackSame(Key, FieldType, Have, Value);
        If IsVia And (Key = 'size_mid') And ((Have = '') Or (Have = '0')) Then
            Notes := Notes + 'row ' + Addr + ': size_mid was written but reads '
                + 'back 0 / unreadable on this build (issues #65, #140): unverified;'
        Else If (Have = '') Or (Not Eq) Then
        Begin
            Result := False;
            Notes := Notes + 'row ' + Addr + ': ' + Key + ' reads ' + Have
                + ' after writing ' + Value + ';';
        End;
        Rec := Rec + ',"' + Key + '":' + RowsCell(FieldType, Have);
    End;
End;

Function RowsPVGuards(Prim : IPCB_Primitive; IsVia : Boolean; Keys : TStringList;
    Vals : TStringList; Types : TStringList; S : Integer; E : Integer; CtxA : String;
    CtxB : String; CtxC : String; XOrg : Integer; YOrg : Integer; Units : String;
    Board : IPCB_Board; Addr : String; Var LayerCache : String) : String;
Var
    F : Integer;
    Key, Name, Value, Have : String;
    L : TLayer;
Begin
    Result := '';
    For F := S To E - 1 Do
    Begin
        Key := Keys.Strings[F];
        If Copy(Key, 1, 1) <> '?' Then Continue;
        Name := Copy(Key, 2, Length(Key));
        Value := Vals.Strings[F];
        Have := RowsPVGet(Prim, IsVia, Name, CtxA, CtxB, CtxC, XOrg, YOrg, Units);
        If (Name = 'layer') Or (Name = 'low_layer') Or (Name = 'high_layer') Then
        Begin
            L := ResolveLayerIdCached(Board, Value, LayerCache);
            If (L = eNoLayer) Or (LayerDisplayName(L) <> Have) Then
                Result := Result + 'row ' + Addr + ': ' + Name + ' is ' + Have
                    + ', not ' + Value + ';';
        End
        Else If Not RowsCondHolds(Types.Strings[F], Have, '=', Value) Then
            Result := Result + 'row ' + Addr + ': ' + Name + ' is ' + Have
                + ', not ' + Value + ';';
    End;
End;

Procedure RowsPVOwnerInfo(Prim : IPCB_Primitive; Var Owner : String; Var Des : String;
    Var Pat : String);
Var
    Comp : IPCB_Component;
    NameText : IPCB_Text;
Begin
    Owner := 'free';
    Des := '';
    Pat := '';
    Try
        If Prim.InComponent Then
        Begin
            Owner := 'component';
            Comp := Prim.Component;
            If Comp <> Nil Then
            Begin
                NameText := Comp.Name;
                If NameText <> Nil Then Des := NameText.Text;
                Pat := Comp.Pattern;
            End;
        End;
    Except End;
End;

Function RowsPVScope(Params : String; Board : IPCB_Board; Units : String; IsVia : Boolean;
    Var NetName : String; Var DesList : String; Var Pattern : String; Var OwnerWanted : String;
    Var HasBounds : Boolean; Var BX1 : Integer; Var BY1 : Integer; Var BX2 : Integer;
    Var BY2 : Integer; Var LayerId : TLayer; Var Code : String) : String;
Var
    BoundsStr, LayerStr : String;
Begin
    Result := '';
    Code := '';
    NetName := Trim(ExtractJsonValue(Params, 'net'));
    DesList := Trim(ExtractJsonValue(Params, 'designator'));
    Pattern := Trim(ExtractJsonValue(Params, 'pattern'));
    OwnerWanted := LowerCase(Trim(ExtractJsonValue(Params, 'owner')));
    If OwnerWanted = '' Then OwnerWanted := 'all';
    If Not RowsPVOneOf(OwnerWanted, '|all|free|component|') Then
    Begin
        Code := 'BAD_SCOPE';
        Result := 'owner is free, component or all, not "' + OwnerWanted + '"';
        Exit;
    End;
    If (OwnerWanted = 'free') And ((DesList <> '') Or (Pattern <> '')) Then
    Begin
        Code := 'BAD_SCOPE';
        Result := 'designator and pattern pick the objects of components; owner=free has none';
        Exit;
    End;
    HasBounds := False;
    BX1 := 0;  BY1 := 0;  BX2 := 0;  BY2 := 0;
    BoundsStr := Trim(ExtractJsonValue(Params, 'bounds'));
    If BoundsStr <> '' Then
    Begin
        If Not RowsPVParseBounds(BoundsStr, BX1, BY1, BX2, BY2) Then
        Begin
            Code := 'BAD_SCOPE';
            Result := 'bounds is x1,y1,x2,y2 as coordinates (whole numbers, 1/10000 mil), not "'
                + BoundsStr + '"';
            Exit;
        End;
        HasBounds := True;
    End;
    LayerId := eNoLayer;
    LayerStr := Trim(ExtractJsonValue(Params, 'layer'));
    If LayerStr <> '' Then
    Begin
        If IsVia Then
        Begin
            Code := 'BAD_LAYER';
            Result := 'A via spans layers: use where on low_layer / high_layer instead of layer';
            Exit;
        End;
        LayerId := ResolveLayerId(Board, LayerStr);
        If LayerId = eNoLayer Then
        Begin
            Code := 'BAD_LAYER';
            Result := 'No layer named "' + LayerStr + '" on this board';
            Exit;
        End;
    End;
End;

Procedure RowsPVConsider(Prim : IPCB_Primitive; DesList : String; Pattern : String;
    OwnerWanted : String; HasBounds : Boolean; BX1 : Integer; BY1 : Integer;
    BX2 : Integer; BY2 : Integer; LayerId : TLayer; Matches : TInterfaceList;
    Seen : TStringList; Var Scanned : Integer);
Var
    Addr, Owner, Des, Pat : String;
    X, Y : Integer;
    Found, Keep : Boolean;
Begin
    Addr := '';
    Try Addr := IntToStr(Prim.I_ObjectAddress); Except End;
    If (Addr = '') Or (Seen.IndexOf(Addr) >= 0) Then Exit;
    Seen.Add(Addr);
    Inc(Scanned);
    RowsPVOwnerInfo(Prim, Owner, Des, Pat);
    Keep := True;
    If (OwnerWanted <> 'all') And (Owner <> OwnerWanted) Then Keep := False;
    If Keep And (DesList <> '') Then Keep := RowsPVInCsv(DesList, Des);
    If Keep And (Pattern <> '') Then Keep := FilterWildMatch(Pat, Pattern);
    If Keep And (LayerId <> eNoLayer) Then
        Try Keep := Prim.Layer = LayerId; Except Keep := False; End;
    If Keep And HasBounds Then
    Begin
        X := PCBPrimitivePos(Prim, False, Found);
        If Found Then Y := PCBPrimitivePos(Prim, True, Found);
        Keep := Found And (X >= BX1) And (X <= BX2) And (Y >= BY1) And (Y <= BY2);
    End;
    If Keep Then Matches.Add(Prim);
End;

Function RowsPVCollect(Board : IPCB_Board; IsVia : Boolean; NetName : String;
    DesList : String; Pattern : String; OwnerWanted : String; HasBounds : Boolean;
    BX1 : Integer; BY1 : Integer; BX2 : Integer; BY2 : Integer; LayerId : TLayer;
    Matches : TInterfaceList; Var Note : String) : Integer;
Var
    Iter : IPCB_BoardIterator;
    Group : IPCB_GroupIterator;
    Spatial : IPCB_SpatialIterator;
    Prim : IPCB_Primitive;
    Net : IPCB_Net;
    Comp : IPCB_Component;
    NameText : IPCB_Text;
    Seen : TStringList;
    Des, Pat, NetHave : String;
    ObjKind, Scanned, Margin : Integer;
    NetFound, Walk : Boolean;
Begin
    Note := '';
    Scanned := 0;
    If IsVia Then ObjKind := eViaObject Else ObjKind := ePadObject;
    Seen := TStringList.Create;
    Seen.Sorted := True;
    Try
        Walk := False;
        If NetName <> '' Then
        Begin
            NetFound := False;
            Iter := Board.BoardIterator_Create;
            Try
                Iter.AddFilter_ObjectSet(MkSet(eNetObject));
                Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
                Iter.AddFilter_Method(eProcessAll);
                Net := Iter.FirstPCBObject;
                While Net <> Nil Do
                Begin
                    NetHave := '';
                    Try NetHave := Net.Name; Except End;
                    If UpperCase(NetHave) = UpperCase(NetName) Then
                    Begin
                        NetFound := True;
                        Group := Net.GroupIterator_Create;
                        Try
                            Group.AddFilter_ObjectSet(MkSet(ObjKind));
                            Group.AddFilter_AllLayers;
                            Prim := Group.FirstPCBObject;
                            While Prim <> Nil Do
                            Begin
                                RowsPVConsider(Prim, DesList, Pattern, OwnerWanted, HasBounds,
                                    BX1, BY1, BX2, BY2, LayerId, Matches, Seen, Scanned);
                                Prim := Group.NextPCBObject;
                            End;
                        Finally
                            Net.GroupIterator_Destroy(Group);
                        End;
                    End;
                    Net := Iter.NextPCBObject;
                End;
            Finally
                Board.BoardIterator_Destroy(Iter);
            End;
            If Not NetFound Then Note := 'no net named "' + NetName + '" on this board';
        End
        Else If (DesList <> '') Or (Pattern <> '') Then
        Begin
            Iter := Board.BoardIterator_Create;
            Try
                Iter.AddFilter_ObjectSet(MkSet(eComponentObject));
                Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
                Iter.AddFilter_Method(eProcessAll);
                Comp := Iter.FirstPCBObject;
                While Comp <> Nil Do
                Begin
                    Des := '';
                    Pat := '';
                    Try
                        NameText := Comp.Name;
                        If NameText <> Nil Then Des := NameText.Text;
                        Pat := Comp.Pattern;
                    Except End;
                    If ((DesList = '') Or RowsPVInCsv(DesList, Des))
                        And ((Pattern = '') Or FilterWildMatch(Pat, Pattern)) Then
                    Begin
                        Group := Comp.GroupIterator_Create;
                        Try
                            Group.AddFilter_ObjectSet(MkSet(ObjKind));
                            Prim := Group.FirstPCBObject;
                            While Prim <> Nil Do
                            Begin
                                RowsPVConsider(Prim, DesList, Pattern, OwnerWanted, HasBounds,
                                    BX1, BY1, BX2, BY2, LayerId, Matches, Seen, Scanned);
                                Prim := Group.NextPCBObject;
                            End;
                        Finally
                            Comp.GroupIterator_Destroy(Group);
                        End;
                    End;
                    Comp := Iter.NextPCBObject;
                End;
            Finally
                Board.BoardIterator_Destroy(Iter);
            End;
        End
        Else If HasBounds Then
        Begin
            Margin := 1000000;    { 100 mil in coordinates }
            Spatial := Board.SpatialIterator_Create;
            Try
                Spatial.AddFilter_ObjectSet(MkSet(ObjKind));
                Spatial.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
                Spatial.AddFilter_Area(BX1 - Margin, BY1 - Margin, BX2 + Margin, BY2 + Margin);
                Prim := Spatial.FirstPCBObject;
                While Prim <> Nil Do
                Begin
                    RowsPVConsider(Prim, DesList, Pattern, OwnerWanted, HasBounds,
                        BX1, BY1, BX2, BY2, LayerId, Matches, Seen, Scanned);
                    Prim := Spatial.NextPCBObject;
                End;
            Finally
                Board.SpatialIterator_Destroy(Spatial);
            End;
            { The index is a shortcut, not the last word (CollectPCBMatches). }
            If Matches.Count = 0 Then
            Begin
                Walk := True;
                Note := 'the spatial search found nothing in bounds; the board was walked';
            End;
        End
        Else
            Walk := True;

        If Walk Then
        Begin
            Iter := Board.BoardIterator_Create;
            Try
                Iter.AddFilter_ObjectSet(MkSet(ObjKind));
                Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
                If OwnerWanted = 'free' Then Iter.AddFilter_Method(eProcessFree)
                Else Iter.AddFilter_Method(eProcessAll);
                Prim := Iter.FirstPCBObject;
                While Prim <> Nil Do
                Begin
                    RowsPVConsider(Prim, DesList, Pattern, OwnerWanted, HasBounds,
                        BX1, BY1, BX2, BY2, LayerId, Matches, Seen, Scanned);
                    Prim := Iter.NextPCBObject;
                End;
            Finally
                Board.BoardIterator_Destroy(Iter);
            End;
        End;
    Finally
        Seen.Free;
    End;
    Result := Scanned;
End;

Function RowsPVPcbRead(Params : String; RequestId : String; IsVia : Boolean) : String;
Var
    CellCache : TStringList;
    Spec, Units, Problem, Code, Path, Line, F, Have, KindName, Note : String;
    NetName, DesList, Pattern, OwnerWanted, Owner, Des, Pat : String;
    Board : IPCB_Board;
    Prim : IPCB_Primitive;
    Matches : TInterfaceList;
    Fields, Types, Conds, Lines, CF, CO, CV, CT : TStringList;
    LayerId : TLayer;
    HasBounds, Keep, More : Boolean;
    BX1, BY1, BX2, BY2, XOrg, YOrg, Offset, Limit, Matched, Scanned, I, J : Integer;
    CellT, CellV : String;
Begin
    Units := ExtractJsonValue(Params, 'units');
    If UnitsProblem(Units) <> '' Then
    Begin
        Result := BuildErrorResponse(RequestId, 'BAD_UNITS', UnitsProblem(Units));
        Exit;
    End;
    Units := 'coord';    { numbers are scaled integers here (RowsCore) }
    If IsVia Then
    Begin
        Spec := RowsPcbViaSpec(0);
        KindName := 'via';
    End
    Else
    Begin
        Spec := RowsPcbPadSpec(0);
        KindName := 'pad';
    End;
    Offset := RowsIntOr(ExtractJsonValue(Params, 'offset'), 0);
    If Offset < 0 Then Offset := 0;
    Limit := RowsIntOr(ExtractJsonValue(Params, 'limit'), 5000);
    If Limit < 0 Then Limit := 0;

    Fields := RowsParseFields(Spec, ExtractJsonValue(Params, 'fields'), Problem);
    Types := RowsFieldTypes(Spec, Fields);
    CellCache := RowsCellCache(Fields.Count);
    Conds := Nil;
    CF := Nil;  CO := Nil;  CV := Nil;  CT := Nil;
    Lines := TStringList.Create;
    Try
        If Problem <> '' Then
        Begin
            Result := BuildErrorResponse(RequestId, 'BAD_FIELD', Problem);
            Exit;
        End;
        Conds := RowsCompileWhere(Spec, ExtractJsonValue(Params, 'where'), Problem);
        If Problem <> '' Then
        Begin
            Result := BuildErrorResponse(RequestId, 'BAD_WHERE', Problem);
            Exit;
        End;
        CF := RowsColumn(Conds, 0);
        CO := RowsColumn(Conds, 1);
        CV := RowsColumn(Conds, 2);
        CT := RowsColumn(Conds, 3);
        Board := RowsFocusedBoard(Path, Problem);
        If Board = Nil Then
        Begin
            Result := BuildErrorResponse(RequestId, 'NO_PCB', Problem);
            Exit;
        End;
        Problem := RowsPVScope(Params, Board, Units, IsVia, NetName, DesList, Pattern,
            OwnerWanted, HasBounds, BX1, BY1, BX2, BY2, LayerId, Code);
        If Problem <> '' Then
        Begin
            Result := BuildErrorResponse(RequestId, Code, Problem);
            Exit;
        End;
        { Absolute board coordinates, as rows pcb/track and the generic X / Y. }
        XOrg := 0;  YOrg := 0;

        Matches := TInterfaceList.Create;
        Scanned := RowsPVCollect(Board, IsVia, NetName, DesList, Pattern, OwnerWanted,
            HasBounds, BX1, BY1, BX2, BY2, LayerId, Matches, Note);

        Matched := 0;
        More := False;
        For J := 0 To Matches.Count - 1 Do
        Begin
            Prim := Matches.Items[J];
            If Prim = Nil Then Continue;
            RowsPVOwnerInfo(Prim, Owner, Des, Pat);
            Keep := True;
            I := 0;
            While Keep And (I < Conds.Count) Do
            Begin
                Have := RowsPVGet(Prim, IsVia, RowsCol(CF, I), Owner, Des, Pat,
                    XOrg, YOrg, Units);
                Keep := RowsCondHolds(RowsCol(CT, I), Have, RowsCol(CO, I), RowsCol(CV, I));
                Inc(I);
            End;
            If Keep Then
            Begin
                Inc(Matched);
                If Matched > Offset Then
                Begin
                    If (Limit > 0) And (Lines.Count >= Limit) Then
                    Begin
                        More := True;
                        Break;
                    End;
                    Line := '';
                    For I := 0 To Fields.Count - 1 Do
                    Begin
                        F := Fields.Strings[I];
                        CellV := RowsPVGet(Prim, IsVia, F, Owner, Des, Pat, XOrg, YOrg, Units);
                        CellT := Types.Strings[I];
                        If ((CellT = 'l') Or (CellT = 'i') Or (CellT = 'a')) And (CellV <> '') Then
                            Line := Line + ',' + CellV
                        Else
                            Line := Line + ',' + RowsCellCached(CellT, CellV, I, CellCache);
                    End;
                    Lines.Add('[' + Copy(Line, 2, Length(Line)) + ']');
                End;
            End;
        End;

        Result := BuildSuccessResponse(RequestId,
            RowsReadReply('pcb', KindName, Units, Fields, Lines, Offset, More,
                Scanned, Note));
    Finally
        CellCache.Free;
        Fields.Free;
        Types.Free;
        If Conds <> Nil Then Conds.Free;
        If CF <> Nil Then CF.Free;
        If CO <> Nil Then CO.Free;
        If CV <> Nil Then CV.Free;
        If CT <> Nil Then CT.Free;
        Lines.Free;
    End;
End;

Function RowsPVPcbWrite(Params : String; RequestId : String; IsVia : Boolean) : String;
Var
    Spec, Units, Problem, Code, Path, KindName, Note, Addr : String;
    NetName, DesList, Pattern, OwnerWanted, Owner, Des, Pat : String;
    Notes, Rec, LayerCache, GeomProblem : String;
    Board : IPCB_Board;
    Prim : IPCB_Primitive;
    Via : IPCB_Via;
    Matches : TInterfaceList;
    Ids, Texts, Hits, Results : TStringList;
    RS, RE, Keys, Vals, Types : TStringList;
    LayerId : TLayer;
    HasBounds, Ok, Indexed, Robots, Verify : Boolean;
    BX1, BY1, BX2, BY2, XOrg, YOrg, J, K, F, S, E, Written, Failed, Before, Held : Integer;
Begin
    Robots := Not RowsUndoOff(Params);
    Verify := Not RowsVerifyOff(Params);
    Units := ExtractJsonValue(Params, 'units');
    If UnitsProblem(Units) <> '' Then
    Begin
        Result := BuildErrorResponse(RequestId, 'BAD_UNITS', UnitsProblem(Units));
        Exit;
    End;
    Units := 'coord';    { numbers are scaled integers here (RowsCore) }
    If IsVia Then
    Begin
        Spec := RowsPcbViaSpec(0);
        KindName := 'via';
    End
    Else
    Begin
        Spec := RowsPcbPadSpec(0);
        KindName := 'pad';
    End;

    Ids := TStringList.Create;
    Texts := TStringList.Create;
    Hits := TStringList.Create;
    Results := TStringList.Create;
    RS := TStringList.Create;
    RE := TStringList.Create;
    Keys := TStringList.Create;
    Vals := TStringList.Create;
    Types := TStringList.Create;
    Try
        { Every row is split once, here; the rest reads the flat table. }
        Problem := RowsTakeRows(Spec, Params, '', Ids, Texts, RS, RE,
            Keys, Vals, Types, Code);
        If Problem <> '' Then
        Begin
            Result := BuildErrorResponse(RequestId, Code, Problem);
            Exit;
        End;
        { The values of a row are checked by rows.py before it is sent        }
        { (rows_rules.py: the only way in); only what needs the document is  }
        { checked here.                                                      }
        For K := 0 To Ids.Count - 1 Do Hits.Add('0');

        Board := RowsFocusedBoard(Path, Problem);
        If Board = Nil Then
        Begin
            Result := BuildErrorResponse(RequestId, 'NO_PCB', Problem);
            Exit;
        End;
        Problem := RowsPVScope(Params, Board, Units, IsVia, NetName, DesList, Pattern,
            OwnerWanted, HasBounds, BX1, BY1, BX2, BY2, LayerId, Code);
        If Problem <> '' Then
        Begin
            Result := BuildErrorResponse(RequestId, Code, Problem);
            Exit;
        End;
        { Absolute board coordinates, as rows pcb/track and the generic X / Y. }
        XOrg := 0;  YOrg := 0;

        Matches := TInterfaceList.Create;
        RowsPVCollect(Board, IsVia, NetName, DesList, Pattern, OwnerWanted,
            HasBounds, BX1, BY1, BX2, BY2, LayerId, Matches, Note);

        { Pass 1: find every row object, check its guards. Nothing written. }
        LayerCache := '';
        Notes := '';
        For J := 0 To Matches.Count - 1 Do
        Begin
            Prim := Matches.Items[J];
            If Prim = Nil Then Continue;
            Addr := '';
            Try Addr := IntToStr(Prim.I_ObjectAddress); Except End;
            K := -1;
            If Addr <> '' Then K := Ids.IndexOf(Addr);
            If K < 0 Then Continue;
            Hits.Strings[K] := '1';
            S := StrToInt(RS.Strings[K]);
            E := StrToInt(RE.Strings[K]);
            RowsPVOwnerInfo(Prim, Owner, Des, Pat);
            Notes := Notes + RowsPVGuards(Prim, IsVia, Keys, Vals, Types, S, E, Owner,
                Des, Pat, XOrg, YOrg, Units, Board, Addr, LayerCache);
            If IsVia Then
            Begin
                Via := Prim;
                GeomProblem := RowsPVViaGeomProblem(Via, RowsFlatValue(Keys, Vals, S, E, 'hole'),
                    RowsFlatValue(Keys, Vals, S, E, 'size'), Units);
                If GeomProblem <> '' Then
                    Notes := Notes + 'row ' + Addr + ': ' + GeomProblem + ';';
            End;
        End;
        For K := 0 To Ids.Count - 1 Do
            If Hits.Strings[K] = '0' Then
                Notes := Notes + 'row ' + Ids.Strings[K] + ': no ' + KindName
                    + ' with that id in the scope given;';
        If Notes <> '' Then
        Begin
            Result := BuildErrorResponse(RequestId, 'ROWS_REFUSED',
                Notes + ' nothing was changed; read the ' + KindName + 's again');
            Exit;
        End;

        { Pass 2: write each object once, all in one edit. }
        Written := 0;
        Failed := 0;
        PcbBeginEdit(0);
        Try
            For J := 0 To Matches.Count - 1 Do
            Begin
                Prim := Matches.Items[J];
                If Prim = Nil Then Continue;
                Addr := '';
                Try Addr := IntToStr(Prim.I_ObjectAddress); Except End;
                K := -1;
                If Addr <> '' Then K := Ids.IndexOf(Addr);
                If K < 0 Then Continue;
                S := StrToInt(RS.Strings[K]);
                E := StrToInt(RE.Strings[K]);
                RowsPVOwnerInfo(Prim, Owner, Des, Pat);
                { Only a VIA's mask can leave the index stale (#208: its box  }
                { includes the mask; a pad's does not, sizes re-index). The   }
                { check costs six spatial searches, so only those rows pay.   }
                Indexed := False;
                If IsVia Then
                    For F := S To E - 1 Do
                        If RowsFlatWrites(Keys, F) And ((Pos('mask', Keys.Strings[F]) > 0)
                            Or (Pos('tenting', Keys.Strings[F]) > 0)) Then
                            Indexed := True;
                If Indexed Then Before := BoardIndexState(Board, Prim);
                Rec := '';
                Ok := RowsPVApply(Prim, IsVia, Keys, Vals, S, E, '', XOrg, YOrg, Units,
                    False, Addr, Notes, Robots);
                If Indexed Then
                Begin
                    Held := EnsureIndexed(Board, Prim, Before);
                    If Held >= 2 Then
                        Notes := Notes + 'row ' + Addr + ': the spatial index may hold the old '
                            + 'box (a search by area can miss it until the board is reopened);';
                End;
                If Verify Then
                    If Not RowsPVCheck(Prim, IsVia, Keys, Vals, Types, S, E, Owner, Des, Pat,
                        XOrg, YOrg, Units, Addr, Rec, Notes) Then
                        Ok := False;
                If Not Ok Then Inc(Failed);
                Inc(Written);
                If Verify Then Results.Add('{"id":"' + Addr + '","ok":' + BoolToJsonStr(Ok) + Rec + '}');
            End;
        Finally
            PcbEndEdit(0);
        End;
        Try Board.ViewManager_FullUpdate; Except End;
        MarkDocDirtyByPath(Board.FileName);

        Result := BuildSuccessResponse(RequestId,
            RowsWriteReply('pcb', KindName, Ids.Count, Written, Failed, 0, Results, Notes));
    Finally
        Ids.Free;  Texts.Free;  Hits.Free;  Results.Free;
        RS.Free;  RE.Free;  Keys.Free;  Vals.Free;  Types.Free;
    End;
End;

Function RowsPcbViaRead(Params : String; RequestId : String) : String;
Begin
    Result := RowsPVPcbRead(Params, RequestId, True);
End;

Function RowsPcbViaWrite(Params : String; RequestId : String) : String;
Begin
    Result := RowsPVPcbWrite(Params, RequestId, True);
End;
