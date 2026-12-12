{ SPDX-License-Identifier: Apache-2.0 }
{ Copyright (c) 2026 George Saliba <george.saliba@salitronic.com>                                      }
{ Modified by eda-ai-agent contributors for the Altium-only bridge. }

Function BindPrimitiveToNet(NetObj : IPCB_Net; Prim : IPCB_Primitive) : Boolean;
Begin
    Result := False;
    If (NetObj = Nil) Or (Prim = Nil) Then Exit;
    Try
        Prim.Net := NetObj;
        NetObj.AddPCBObject(Prim);
        Result := True;
    Except
        { The callers do not check Result: the object stays on no net. }
        NoteWriteFailed('put primitive on its net');
    End;
End;

Function FindNetByName(Board : IPCB_Board; NetName : String) : IPCB_Net;
Var
    Iterator : IPCB_BoardIterator;
    Net : IPCB_Net;
Begin
    Result := Nil;
    Iterator := Board.BoardIterator_Create;
    Iterator.AddFilter_ObjectSet(MkSet(eNetObject));
    Iterator.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
    Iterator.AddFilter_Method(eProcessAll);
    Net := Iterator.FirstPCBObject;
    While Net <> Nil Do
    Begin
        If Net.Name = NetName Then
        Begin
            Result := Net;
            Break;
        End;
        Net := Iterator.NextPCBObject;
    End;
    Board.BoardIterator_Destroy(Iterator);
End;

Function ClearanceGapMM(Board : IPCB_Board; RuleName : String) : String;
Var
    Iter : IPCB_BoardIterator;
    ClearRule : IPCB_ClearanceConstraint;
    Kind : Integer;
Begin
    Result := '';
    Iter := Board.BoardIterator_Create;
    Try
        Iter.AddFilter_ObjectSet(MkSet(eRuleObject));
        Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Iter.AddFilter_Method(eProcessAll);
        ClearRule := Iter.FirstPCBObject;
        While ClearRule <> Nil Do
        Begin
            If ClearRule.Name = RuleName Then
            Begin
                Kind := -1;
                Try Kind := ClearRule.RuleKind; Except Kind := -1; End;
                If (Kind = eRule_Clearance) Or (Kind = 24) Or (Kind = 52) Or (Kind = 63) Then
                    Try Result := FloatToJsonStr(CoordToMM(ClearRule.Gap)); Except Result := ''; End;
                Break;
            End;
            ClearRule := Iter.NextPCBObject;
        End;
    Finally
        Board.BoardIterator_Destroy(Iter);
    End;
End;

Function PCB_GetDesignRules(Params : String; RequestId : String) : String;
Var
    Board : IPCB_Board;
    Iterator : IPCB_BoardIterator;
    Rule : IPCB_Rule;
    JsonItems, RuleTypeStr, GapStr : String;
    First, FromSch, RuleChecked : Boolean;
    Count, GapIdx : Integer;
    GapNames, GapValues : TStringList;
    GapIter : IPCB_BoardIterator;
    ClearRule : IPCB_ClearanceConstraint;
    Kind : Integer;
Begin
    Board := GetPCBBoardAnywhere(0);
    If Board = Nil Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NO_PCB', 'No PCB document is active');
        Exit;
    End;

    { The clearance-family gaps first, typed, because the descriptor of a  }
    { Board Outline Clearance rule says Gap=0mil whatever it holds (see     }
    { ClearanceGapMM).                                                      }
    GapNames := TStringList.Create;
    GapValues := TStringList.Create;
    GapIter := Board.BoardIterator_Create;
    Try
        GapIter.AddFilter_ObjectSet(MkSet(eRuleObject));
        GapIter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        GapIter.AddFilter_Method(eProcessAll);
        ClearRule := GapIter.FirstPCBObject;
        While ClearRule <> Nil Do
        Begin
            Kind := -1;
            Try Kind := ClearRule.RuleKind; Except Kind := -1; End;
            If (Kind = eRule_Clearance) Or (Kind = 24) Or (Kind = 52) Or (Kind = 63) Then
            Begin
                GapStr := '';
                Try GapStr := FloatToJsonStr(CoordToMM(ClearRule.Gap)); Except End;
                If GapStr <> '' Then
                Begin
                    GapNames.Add(ClearRule.Name);
                    GapValues.Add(GapStr);
                End;
            End;
            ClearRule := GapIter.NextPCBObject;
        End;
    Finally
        Board.BoardIterator_Destroy(GapIter);
    End;

    JsonItems := '';
    First := True;
    Count := 0;

    Iterator := Board.BoardIterator_Create;
    Iterator.AddFilter_ObjectSet(MkSet(eRuleObject));
    Iterator.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
    Iterator.AddFilter_Method(eProcessAll);

    Rule := Iterator.FirstPCBObject;
    While Rule <> Nil Do
    Begin
        If Not First Then JsonItems := JsonItems + ',';
        First := False;

        // Get rule type as string
        Try
            RuleTypeStr := IntToStr(Rule.RuleKind);
        Except
            RuleTypeStr := 'unknown';
        End;

        JsonItems := JsonItems + '{"name":"' + EscapeJsonString(Rule.Name) + '",'
            + '"rule_kind":' + RuleTypeStr + ','
            + '"enabled":' + BoolToJsonStr(Rule.Enabled) + ','
            + '"priority":' + IntToStr(Rule.Priority) + ','
            + '"scope_1":"' + EscapeJsonString(Rule.Scope1Expression) + '",'
            + '"scope_2":"' + EscapeJsonString(Rule.Scope2Expression) + '",'
            + '"comment":"' + EscapeJsonString(Rule.Comment) + '",'
            + '"descriptor":"' + EscapeJsonString(Rule.Descriptor) + '"';
        { True for a rule that comes from a directive or parameter on the    }
        { schematic: it is rewritten from there at the next update.          }
        FromSch := False;
        Try FromSch := Rule.DefinedByLogicalDocument; Except FromSch := False; End;
        JsonItems := JsonItems + ',"from_schematic":' + BoolToJsonStr(FromSch);
        { Whether a batch DRC checks it: a rule can be enabled and still  }
        { left out of every check (pcb_set_rules_enabled flips this).      }
        RuleChecked := True;
        Try RuleChecked := Rule.DRCEnabled; Except RuleChecked := True; End;
        JsonItems := JsonItems + ',"drc_enabled":' + BoolToJsonStr(RuleChecked);
        GapIdx := GapNames.IndexOf(Rule.Name);
        If GapIdx >= 0 Then
            JsonItems := JsonItems + ',"gap_mm":' + GapValues[GapIdx];
        JsonItems := JsonItems + '}';
        Inc(Count);
        Rule := Iterator.NextPCBObject;
    End;
    Board.BoardIterator_Destroy(Iterator);
    GapNames.Free;
    GapValues.Free;

    Result := BuildSuccessResponse(RequestId,
        '{"rules":[' + JsonItems + '],"count":' + IntToStr(Count)
        + ',"board_path":"' + EscapeJsonString(Board.FileName) + '"}');
End;

Function PCB_FindRuleByName(Board : IPCB_Board; RuleName : String) : IPCB_Rule;
Var
    Iterator : IPCB_BoardIterator;
    Rule : IPCB_Rule;
Begin
    Result := Nil;
    Iterator := Board.BoardIterator_Create;
    Iterator.AddFilter_ObjectSet(MkSet(eRuleObject));
    Iterator.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
    Iterator.AddFilter_Method(eProcessAll);
    Rule := Iterator.FirstPCBObject;
    While Rule <> Nil Do
    Begin
        If Rule.Name = RuleName Then
        Begin
            Result := Rule;
            Break;
        End;
        Rule := Iterator.NextPCBObject;
    End;
    Board.BoardIterator_Destroy(Iterator);
End;

Function RuleMilsTook(Got : Integer; Wanted : String) : Boolean;
Begin
    Result := Abs(CoordToMilsF(Got) - StrToFloatDef(Wanted, -1)) < 0.01;
End;

Function RuleExtrasMatched(Board : IPCB_Board; RuleName, Params : String; Var Missed : String) : String;
Var
    Iter : IPCB_BoardIterator;
    R : IPCB_MatchedNetLengthsConstraint;
    TolS, ModeS, ModeNow : String;
Begin
    Result := '';
    TolS := ExtractJsonValue(Params, 'matched_tolerance_mils');
    ModeS := LowerCase(ExtractJsonValue(Params, 'matched_mode'));
    Iter := Board.BoardIterator_Create;
    Try
        Iter.AddFilter_ObjectSet(MkSet(eRuleObject));
        Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Iter.AddFilter_Method(eProcessAll);
        R := Iter.FirstPCBObject;
        While R <> Nil Do
        Begin
            If (R.RuleKind = 4) And (R.Name = RuleName) Then
            Begin
                If TolS <> '' Then
                Begin
                    R.Tolerance := MilsToCoordF(StrToFloatDef(TolS, 0));
                    If Not RuleMilsTook(R.Tolerance, TolS) Then Missed := Missed + '"matched_tolerance_mils",';
                End;
                If ModeS <> '' Then
                Begin
                    R.CheckNetsInDiffPair := (ModeS = 'within_pair');
                    If R.CheckNetsInDiffPair <> (ModeS = 'within_pair') Then Missed := Missed + '"matched_mode",';
                End;
                If R.CheckNetsInDiffPair Then ModeNow := 'within_pair' Else ModeNow := 'group';
                Result := '"matched_tolerance_mils":' + FloatToJsonStr(CoordToMilsF(R.Tolerance))
                    + ',"matched_mode":"' + ModeNow + '"'
                    + ',"checks":{"within_pair":' + BoolToJsonStr(R.CheckNetsInDiffPair)
                    + ',"pair_to_pair":' + BoolToJsonStr(R.CheckDiffPairVsDiffPair)
                    + ',"xsignals":' + BoolToJsonStr(R.CheckBetweenXSignals)
                    + ',"other_objects":' + BoolToJsonStr(R.CheckOtherElectricalObjects) + '}'
                    + ',"matched_use_delay_units":' + BoolToJsonStr(R.UseDelayUnits);
                Break;
            End;
            R := Iter.NextPCBObject;
        End;
    Finally
        Board.BoardIterator_Destroy(Iter);
    End;
End;

Function ClearanceKindName(I : Integer) : String;
Begin
    Result := '';
    If I = 0 Then Result := 'Track'
    Else If I = 1 Then Result := 'Arc'
    Else If I = 2 Then Result := 'SMDPad'
    Else If I = 3 Then Result := 'THPad'
    Else If I = 4 Then Result := 'Via'
    Else If I = 5 Then Result := 'Fill'
    Else If I = 6 Then Result := 'Poly'
    Else If I = 7 Then Result := 'Region'
    Else If I = 8 Then Result := 'Text';
End;

Function ClearanceKindByName(Name : String) : Integer;
Var
    I : Integer;
Begin
    Result := -1;
    For I := 0 To 8 Do
        If LowerCase(ClearanceKindName(I)) = LowerCase(Name) Then Result := I;
End;

Function ClearanceProbe(I : Integer) : IPCB_Primitive;
Var
    Pad : IPCB_Pad;
    P : IPCB_Primitive;
Begin
    P := Nil;
    Try
        If I = 0 Then P := PCBServer.PCBObjectFactory(eTrackObject, eNoDimension, eCreate_Default)
        Else If I = 1 Then P := PCBServer.PCBObjectFactory(eArcObject, eNoDimension, eCreate_Default)
        Else If (I = 2) Or (I = 3) Then
        Begin
            Pad := PCBServer.PCBObjectFactory(ePadObject, eNoDimension, eCreate_Default);
            If I = 2 Then
            Begin
                Pad.Layer := eTopLayer;
                Pad.HoleSize := 0;
            End
            Else
            Begin
                Pad.Layer := eMultiLayer;
                Pad.HoleSize := MilsToCoordF(30);
            End;
            P := Pad;
        End
        Else If I = 4 Then P := PCBServer.PCBObjectFactory(eViaObject, eNoDimension, eCreate_Default)
        Else If I = 5 Then P := PCBServer.PCBObjectFactory(eFillObject, eNoDimension, eCreate_Default)
        Else If I = 6 Then P := PCBServer.PCBObjectFactory(ePolyObject, eNoDimension, eCreate_Default)
        Else If I = 7 Then P := PCBServer.PCBObjectFactory(eRegionObject, eNoDimension, eCreate_Default)
        Else If I = 8 Then P := PCBServer.PCBObjectFactory(eTextObject, eNoDimension, eCreate_Default);
        If (P <> Nil) And (I <> 2) And (I <> 3) And (I <> 4) Then P.Layer := eTopLayer;
    Except
        P := Nil;
    End;
    Result := P;
End;

Function ClearanceCellAt(Rule : IPCB_ClearanceConstraint; A, B, Want : Integer) : Integer;
Var
    P1, P2 : IPCB_Primitive;
    Got : Integer;
Begin
    Got := -1;
    P1 := ClearanceProbe(A);
    P2 := ClearanceProbe(B);
    If (P1 <> Nil) And (P2 <> Nil) Then
    Begin
        Try
            If Want >= 0 Then
            Begin
                Rule.SetClearance(P1, P2, Want);
                Rule.SetClearance(P2, P1, Want);
            End;
            Got := Rule.GetClearance(P1, P2);
        Except
            Got := -1;
        End;
    End;
    If P1 <> Nil Then
    Begin
        Try PCBServer.DestroyPCBObject(P1); Except End;
    End;
    If P2 <> Nil Then
    Begin
        Try PCBServer.DestroyPCBObject(P2); Except End;
    End;
    Result := Got;
End;

Function ClearanceCellsJson(Rule : IPCB_ClearanceConstraint) : String;
Var
    A, B, V : Integer;
    S : String;
Begin
    S := '';
    For A := 0 To 8 Do
        For B := A To 8 Do
        Begin
            V := ClearanceCellAt(Rule, A, B, -1);
            If S <> '' Then S := S + ',';
            S := S + '"' + ClearanceKindName(A) + '-' + ClearanceKindName(B) + '":';
            If V < 0 Then S := S + 'null'
            Else S := S + FloatToJsonStr(CoordToMilsF(V));
        End;
    Result := '"object_clearances":{' + S + '}';
End;

Function ClearanceCellsWrite(Rule : IPCB_ClearanceConstraint; Spec : String; Var Missed : String) : Integer;
Var
    Rest, One, NA, NB : String;
    P, A, B, A0, A1, B0, B1, Count, Want : Integer;
Begin
    Count := 0;
    Rest := Spec;
    PCBServer.SendMessageToRobots(Rule.I_ObjectAddress, c_Broadcast, PCBM_BeginModify, c_NoEventData);
    While Rest <> '' Do
    Begin
        P := Pos(';', Rest);
        If P = 0 Then
        Begin
            One := Rest;
            Rest := '';
        End
        Else
        Begin
            One := Copy(Rest, 1, P - 1);
            Rest := Copy(Rest, P + 1, Length(Rest));
        End;
        P := Pos('=', One);
        If P > 0 Then
        Begin
            Want := MilsToCoordF(StrToFloatDef(Copy(One, P + 1, Length(One)), 0));
            One := Copy(One, 1, P - 1);
            P := Pos('-', One);
            NA := Copy(One, 1, P - 1);
            NB := Copy(One, P + 1, Length(One));
            A0 := ClearanceKindByName(NA);
            A1 := A0;
            If NA = '*' Then
            Begin
                A0 := 0;
                A1 := 8;
            End;
            B0 := ClearanceKindByName(NB);
            B1 := B0;
            If NB = '*' Then
            Begin
                B0 := 0;
                B1 := 8;
            End;
            If (P = 0) Or (A0 < 0) Or (B0 < 0) Then
                Missed := Missed + '"' + EscapeJsonString(One) + '",'
            Else
                For A := A0 To A1 Do
                    For B := B0 To B1 Do
                    Begin
                        Inc(Count);
                        If ClearanceCellAt(Rule, A, B, Want) <> Want Then
                            Missed := Missed + '"' + ClearanceKindName(A) + '-' + ClearanceKindName(B) + '",';
                    End;
        End;
    End;
    PCBServer.SendMessageToRobots(Rule.I_ObjectAddress, c_Broadcast, PCBM_EndModify, c_NoEventData);
    Result := Count;
End;

Function ClearanceTable(Board : IPCB_Board; RuleName, Spec : String; Var Written : Integer; Var Missed : String) : String;
Var
    Iter : IPCB_BoardIterator;
    R : IPCB_ClearanceConstraint;
Begin
    Result := '';
    Iter := Board.BoardIterator_Create;
    Try
        Iter.AddFilter_ObjectSet(MkSet(eRuleObject));
        Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Iter.AddFilter_Method(eProcessAll);
        R := Iter.FirstPCBObject;
        While R <> Nil Do
        Begin
            If (R.RuleKind = eRule_Clearance) And (R.Name = RuleName) Then
            Begin
                If Spec <> '' Then Written := ClearanceCellsWrite(R, Spec, Missed);
                Result := ClearanceCellsJson(R);
                Break;
            End;
            R := Iter.NextPCBObject;
        End;
    Finally
        Board.BoardIterator_Destroy(Iter);
    End;
End;

Function SilkMaskToCopper(Board : IPCB_Board; RuleName, SetTo : String) : String;
Var
    Iter : IPCB_BoardIterator;
    R : IPCB_SilkToSolderMaskClearanceRule;
Begin
    Result := '';
    Iter := Board.BoardIterator_Create;
    Try
        Iter.AddFilter_ObjectSet(MkSet(eRuleObject));
        Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Iter.AddFilter_Method(eProcessAll);
        R := Iter.FirstPCBObject;
        While R <> Nil Do
        Begin
            If (R.RuleKind = 54) And (R.Name = RuleName) Then
            Begin
                If SetTo <> '' Then
                Begin
                    PCBServer.SendMessageToRobots(R.I_ObjectAddress, c_Broadcast, PCBM_BeginModify, c_NoEventData);
                    Try R.SetState_IsClearanceToExposedCopper(SetTo = 'true'); Except NoteWriteFailed('rule IsClearanceToExposedCopper'); End;
                    PCBServer.SendMessageToRobots(R.I_ObjectAddress, c_Broadcast, PCBM_EndModify, c_NoEventData);
                End;
                Try Result := BoolToJsonStr(R.GetState_IsClearanceToExposedCopper); Except Result := ''; End;
                Break;
            End;
            R := Iter.NextPCBObject;
        End;
    Finally
        Board.BoardIterator_Destroy(Iter);
    End;
End;

Function PCB_GetRuleProperties(Params : String; RequestId : String) : String;
Var
    Board : IPCB_Board;
    Rule : IPCB_Rule;
    RuleName, GapField, MatchedField, MatchedMissed : String;
    CellCount : Integer;
Begin
    Board := GetPCBBoardAnywhere(0);
    If Board = Nil Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NO_PCB', 'No PCB document is active');
        Exit;
    End;

    RuleName := ExtractJsonValue(Params, 'name');
    If RuleName = '' Then
    Begin
        Result := BuildErrorResponse(RequestId, 'MISSING_PARAM', '"name" parameter is required');
        Exit;
    End;

    Rule := PCB_FindRuleByName(Board, RuleName);
    If Rule = Nil Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NOT_FOUND', 'Rule not found: ' + RuleName);
        Exit;
    End;

    GapField := ClearanceGapMM(Board, RuleName);
    If GapField <> '' Then GapField := ',"gap_mm":' + GapField;
    If Rule.RuleKind = eRule_Clearance Then
    Begin
        MatchedMissed := '';
        CellCount := 0;
        MatchedField := ClearanceTable(Board, RuleName, '', CellCount, MatchedMissed);
        If MatchedField <> '' Then GapField := GapField + ',' + MatchedField;
    End;
    If Rule.RuleKind = 54 Then
    Begin
        MatchedField := SilkMaskToCopper(Board, RuleName, '');
        If MatchedField = '' Then MatchedField := 'null';
        GapField := GapField + ',"clearance_to_exposed_copper":' + MatchedField;
    End;
    Try
        GapField := GapField + ',"scope_1":"' + EscapeJsonString(Rule.Scope1Expression)
            + '","scope_2":"' + EscapeJsonString(Rule.Scope2Expression)
            + '","comment":"' + EscapeJsonString(Rule.Comment) + '"';
    Except
    End;
    If Rule.RuleKind = 4 Then
    Begin
        MatchedMissed := '';
        MatchedField := RuleExtrasMatched(Board, RuleName, '', MatchedMissed);
        If MatchedField <> '' Then GapField := GapField + ',"settings":{' + MatchedField + '}';
    End;

    Result := BuildSuccessResponse(RequestId,
        '{"name":"' + EscapeJsonString(Rule.Name) + '",'
        + '"rule_kind":' + IntToStr(Rule.RuleKind) + ','
        + '"enabled":' + BoolToJsonStr(Rule.Enabled) + ','
        + '"priority":' + IntToStr(Rule.Priority) + ','
        + '"descriptor":"' + EscapeJsonString(Rule.Descriptor) + '"'
        + GapField + '}');
End;

Function DrcReportAge(ReportPath : String) : Integer;
Begin
    Result := -1;
    If ReportPath = '' Then Exit;
    Try Result := FileAge(ReportPath); Except Result := -1; End;
End;

Function DrcOutputsReportPath(Board : IPCB_Board) : String;
Var
    Workspace : IWorkspace;
    Project : IProject;
    P, I : Integer;
    BoardPath, OutDir : String;
Begin
    Result := '';
    BoardPath := '';
    Try BoardPath := Board.FileName; Except End;
    If BoardPath = '' Then Exit;
    Try Workspace := GetWorkspace; Except Workspace := Nil; End;
    If Workspace = Nil Then Exit;
    For P := 0 To Workspace.DM_ProjectCount - 1 Do
    Begin
        Project := Workspace.DM_Projects(P);
        If Project = Nil Then Continue;
        For I := 0 To Project.DM_LogicalDocumentCount - 1 Do
            If UpperCase(Project.DM_LogicalDocuments(I).DM_FullPath) = UpperCase(BoardPath) Then
            Begin
                OutDir := '';
                Try OutDir := Project.DM_GetOutputPath; Except End;
                If OutDir = '' Then Exit;
                If Copy(OutDir, Length(OutDir), 1) <> '\' Then OutDir := OutDir + '\';
                Result := OutDir + 'Design Rule Check - '
                    + ChangeFileExt(ExtractFileName(BoardPath), '') + '.drc';
                Exit;
            End;
    End;
End;

Function BuildViolationJson(Violation : IPCB_Violation) : String;
Var
    RuleName, P1Desc, P2Desc, P1Net, P2Net, P1Type, P2Type : String;
    P1X, P1Y, P2X, P2Y, VX, VY : Double;
    P1Layer, P2Layer, VLayer : String;
    BBox : TCoordRect;
    Prim : IPCB_Primitive;
Begin
    Result := '{';
    Try Result := Result + '"name":"' + EscapeJsonString(Violation.Name) + '"'; Except Result := Result + '"name":""'; End;
    Try Result := Result + ',"description":"' + EscapeJsonString(Violation.Description) + '"'; Except End;
    RuleName := '';
    Try If Violation.Rule <> Nil Then RuleName := Violation.Rule.Name; Except End;
    Result := Result + ',"rule":"' + EscapeJsonString(RuleName) + '"';

    { Violation's own bounding rectangle -- usable as a "go here" hint.    }
    VX := 0; VY := 0; VLayer := '';
    Try
        BBox := Violation.BoundingRectangle;
        VX := CoordToMilsF((BBox.Left + BBox.Right) Div 2);
        VY := CoordToMilsF((BBox.Bottom + BBox.Top) Div 2);
    Except End;
    Try VLayer := LayerDisplayName(Violation.Layer); Except End;
    Result := Result + ',"x_mils":' + FloatToJsonStr(VX);
    Result := Result + ',"y_mils":' + FloatToJsonStr(VY);
    Result := Result + ',"layer":"' + EscapeJsonString(VLayer) + '"';

    P1Desc := ''; P1Net := ''; P1Type := ''; P1X := 0; P1Y := 0; P1Layer := '';
    Try
        Prim := Violation.Primitive1;
        If Prim <> Nil Then
        Begin
            Try P1Desc := Prim.Detail; Except End;
            Try If Prim.Net <> Nil Then P1Net := Prim.Net.Name; Except End;
            Try P1Type := ObjectIDToObjectName(Prim.ObjectId); Except End;
            Try
                BBox := Prim.BoundingRectangle;
                P1X := CoordToMilsF((BBox.Left + BBox.Right) Div 2);
                P1Y := CoordToMilsF((BBox.Bottom + BBox.Top) Div 2);
            Except End;
            Try P1Layer := LayerDisplayName(Prim.Layer); Except End;
        End;
    Except End;
    Result := Result + ',"primitive1":' + JsonObj(
        JsonStr('detail', P1Desc) + ',' +
        JsonStr('type', P1Type) + ',' +
        JsonStr('net', P1Net) + ',' +
        JsonStr('layer', P1Layer) + ',' +
        JsonFloat('x_mils', P1X) + ',' +
        JsonFloat('y_mils', P1Y)
    );

    P2Desc := ''; P2Net := ''; P2Type := ''; P2X := 0; P2Y := 0; P2Layer := '';
    Try
        Prim := Violation.Primitive2;
        If Prim <> Nil Then
        Begin
            Try P2Desc := Prim.Detail; Except End;
            Try If Prim.Net <> Nil Then P2Net := Prim.Net.Name; Except End;
            Try P2Type := ObjectIDToObjectName(Prim.ObjectId); Except End;
            Try
                BBox := Prim.BoundingRectangle;
                P2X := CoordToMilsF((BBox.Left + BBox.Right) Div 2);
                P2Y := CoordToMilsF((BBox.Bottom + BBox.Top) Div 2);
            Except End;
            Try P2Layer := LayerDisplayName(Prim.Layer); Except End;
        End;
    Except End;
    Result := Result + ',"primitive2":' + JsonObj(
        JsonStr('detail', P2Desc) + ',' +
        JsonStr('type', P2Type) + ',' +
        JsonStr('net', P2Net) + ',' +
        JsonStr('layer', P2Layer) + ',' +
        JsonFloat('x_mils', P2X) + ',' +
        JsonFloat('y_mils', P2Y)
    );
    Result := Result + '}';
End;

Function DrcViolationsJson(Board : IPCB_Board) : String;
Var
    Iterator : IPCB_BoardIterator;
    Violation : IPCB_Violation;
    ViolationCount : Integer;
    JsonItems : String;
Begin
    ViolationCount := 0;
    JsonItems := '';
    Iterator := Board.BoardIterator_Create;
    Iterator.AddFilter_ObjectSet(MkSet(eViolationObject));
    Iterator.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
    Iterator.AddFilter_Method(eProcessAll);
    Violation := Iterator.FirstPCBObject;
    While Violation <> Nil Do
    Begin
        Inc(ViolationCount);
        If ViolationCount <= 100 Then
        Begin
            If JsonItems <> '' Then JsonItems := JsonItems + ',';
            JsonItems := JsonItems + BuildViolationJson(Violation);
        End;
        Violation := Iterator.NextPCBObject;
    End;
    Board.BoardIterator_Destroy(Iterator);
    Result := '"violation_count":' + IntToStr(ViolationCount)
        + ',"violations":[' + JsonItems + ']';
End;

Function DrcBatchReason(ReportPresent : Boolean) : String;
Begin
    Result := '';
    If ReportPresent Then Exit;
    Result := ',"reason":"The batch check wrote no report, so it is not '
        + 'confirmed to have run, and the violations listed are whatever an '
        + 'earlier check left on the board. pcb_get_clearance_violations reads '
        + 'those; allow_modal=true runs the check through the Design Rule '
        + 'Checker dialog instead, which needs a person to press Run."';
End;

Function DrcShelvedPolygons(Board : IPCB_Board) : String;
Var
    Iter : IPCB_BoardIterator;
    Poly : IPCB_Polygon;
    PolyName : String;
Begin
    Result := '';
    Iter := Board.BoardIterator_Create;
    Try
        Iter.AddFilter_ObjectSet(MkSet(ePolyObject));
        Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Iter.AddFilter_Method(eProcessAll);
        Poly := Iter.FirstPCBObject;
        While Poly <> Nil Do
        Begin
            If Not Poly.Poured Then
            Begin
                PolyName := '';
                Try PolyName := Poly.Name; Except PolyName := ''; End;
                If PolyName = '' Then PolyName := '(unnamed)';
                If Result <> '' Then Result := Result + ', ';
                Result := Result + PolyName;
            End;
            Poly := Iter.NextPCBObject;
        End;
    Finally
        Board.BoardIterator_Destroy(Iter);
    End;
End;

Function PCB_RunDRC(Params : String; RequestId : String) : String;
Var
    Board : IPCB_Board;
    JsonItems, ReportPath, AllowStr, OutputsPath, ShelvedPolys : String;
    ReportPresent, AllowModal, ReportFresh, BatchOk : Boolean;
    ReportBefore, ReportAfter, OutputsBefore, OutputsAfter : Integer;
    BoardDoc : IServerDocument;
Begin
    Board := GetPCBBoardAnywhere(0);
    If Board = Nil Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NO_PCB', 'No PCB document is active');
        Exit;
    End;

    { PCB:DesignRuleCheck is the documented process (TR0124 Server Process  }
    { Reference v1.5; "PCB:RunDRC" does not exist) -- but it raises the      }
    { MODAL "Design Rule Checker" setup dialog and BLOCKS this              }
    { single-threaded polling loop until a human clicks it. Observed: one   }
    { call left the loop dead for 30+ min, the client timed out at 1800 s,  }
    { and a scripting-engine access violation sat hidden behind the dialog. }
    { No parameter suppresses that dialog, so this route is OPT-IN: the     }
    { caller passes allow_modal=true and accepts the block. The default is  }
    { the batch check just below, which has no dialog at all.               }
    AllowStr := LowerCase(ExtractJsonValue(Params, 'allow_modal'));
    AllowModal := (AllowStr = 'true') Or (AllowStr = '1');

    { THE DEFAULT IS THE BATCH CHECK, WHICH OPENS NO DIALOG.                 }
    { IPCB_Board.RunBatchDesignRuleCheck(ReportFilename, ReportFormat,      }
    { DisplayReportFile, PublishToWeb) : Boolean; the format is             }
    { TDRCReportFileFormat, whose                                           }
    { names run eDRC_HTML, eDRC_Text, used here as the literal 0 because an  }
    { unknown identifier halts the loop. The modal route above blocked every }
    { bridge session at once: on 2026-10-23 all 10 times the bridge was      }
    { blocked by a modal, it was this dialog left open by a pcb_run_drc.     }
    { It runs on the board object, so the focus never moves. The report goes }
    { to the workspace, never the user's project folder, and the old one is  }
    { deleted first: a report present afterwards is this run's.             }
    If Not AllowModal Then
    Begin
        ShelvedPolys := DrcShelvedPolygons(Board);
        If ShelvedPolys <> '' Then
        Begin
            Result := BuildErrorResponse(RequestId, 'SHELVED_POLYGONS',
                'Batch DRC refused because shelved polygon(s) trigger a blocking '
                + 'modal dialog in Altium: ' + ShelvedPolys
                + '. Call pcb_repour_polygons(restore_shelved=True) first, '
                + 'or pass allow_modal=true.');
        End
        Else
        Begin
            ReportPath := WorkspaceDir + 'eda_ai_drc_batch_report.html';
            Try If FileExists(ReportPath) Then DeleteFile(ReportPath); Except End;
            BatchOk := False;
            Try
                BatchOk := Board.RunBatchDesignRuleCheck(ReportPath, 0, False, False);
            Except
                BatchOk := False;
            End;
            ReportPresent := False;
            Try ReportPresent := FileExists(ReportPath); Except End;
            Result := BuildSuccessResponse(RequestId,
                '{' + DrcViolationsJson(Board) + ','
                + '"mode":"batch",'
                + '"board_path":"' + EscapeJsonString(Board.FileName) + '",'
                + '"drc_triggered":true,'
                + '"drc_confirmed":' + BoolToJsonStr(ReportPresent) + ','
                + '"batch_returned":' + BoolToJsonStr(BatchOk) + ','
                + '"report_present":' + BoolToJsonStr(ReportPresent) + ','
                + '"report_path":"' + EscapeJsonString(ReportPath) + '"'
                + DrcBatchReason(ReportPresent) + '}');
        End;
        Exit;
    End;

    { Altium writes a .DRC report beside the board each time the check runs. }
    { Its file age is read before and after the run: if it changed, the     }
    { check ran. If the dialog was cancelled the age is unchanged, even when }
    { a report from an earlier run is sitting there. FileAge gives -1 for a }
    { missing file, so a report that appears during the call counts too.   }
    { File ages tick every two seconds, so a run that lands in the same     }
    { tick as the last one reads as not confirmed. That errs the safe way.  }
    { Two places are watched: beside the board, and the project output     }
    { folder where AD25 writes it. The one that changed is reported.       }
    ReportPath := '';
    Try ReportPath := ChangeFileExt(Board.FileName, '.DRC'); Except End;
    ReportBefore := DrcReportAge(ReportPath);
    OutputsPath := DrcOutputsReportPath(Board);
    OutputsBefore := DrcReportAge(OutputsPath);

    { PCB:DesignRuleCheck acts on the CURRENT board. The first run opens   }
    { its report, which takes the focus, so every later run in a session   }
    { checked nothing and returned the old report. Show the board first.   }
    BoardDoc := Nil;
    Try BoardDoc := Client.GetDocumentByPath(Board.FileName); Except BoardDoc := Nil; End;
    If BoardDoc <> Nil Then
    Begin
        Try Client.ShowDocument(BoardDoc); Except End;
    End;

    ResetParameters;
    RunProcess('PCB:DesignRuleCheck');

    ReportAfter := DrcReportAge(ReportPath);
    ReportFresh := (ReportAfter >= 0) And (ReportAfter > ReportBefore);
    OutputsAfter := DrcReportAge(OutputsPath);
    If (Not ReportFresh) And (OutputsAfter >= 0) And (OutputsAfter > OutputsBefore) Then
    Begin
        ReportFresh := True;
        ReportPath := OutputsPath;
    End;

    JsonItems := DrcViolationsJson(Board);

    { A cancelled Design Rule Checker dialog used to return violation_count }
    { 0 with an empty list, the same answer as a board that passes. There  }
    { is no silent form of the process, so the answer carries whether the  }
    { report was rewritten, and drc_confirmed is true only when it was. A  }
    { report that merely exists proves nothing: any earlier run leaves one. }
    { Nothing is deleted to force a fresh report, since that would remove a }
    { file from the user's project folder.                                  }
    ReportPresent := False;
    If ReportPath <> '' Then
        Try ReportPresent := FileExists(ReportPath); Except End;

    If Not ReportFresh Then
        Result := BuildSuccessResponse(RequestId,
            '{' + JsonItems + ','
            + '"mode":"dialog",'
            + '"drc_triggered":true,'
            + '"drc_confirmed":false,'
            + '"report_present":' + BoolToJsonStr(ReportPresent) + ','
            + '"report_path":"' + EscapeJsonString(ReportPath) + '",'
            + '"reason":"The .DRC report was not rewritten during this call, so '
            + 'the check is not confirmed to have run. A cancelled Design Rule '
            + 'Checker dialog looks like this. The violations listed, or a count '
            + 'of 0, are whatever an earlier run left on the board. It also '
            + 'happens when the run finished within two seconds of the previous '
            + 'report (run it again), or when Create Report File is off in the '
            + 'Design Rule Checker (turn it on)."}')
    Else
        Result := BuildSuccessResponse(RequestId,
            '{' + JsonItems + ','
            + '"mode":"dialog",'
            + '"drc_triggered":true,'
            + '"drc_confirmed":true,'
            + '"report_present":' + BoolToJsonStr(ReportPresent) + ','
            + '"report_path":"' + EscapeJsonString(ReportPath) + '"}');
End;

Function StackBoard(Params, RequestId : String; Var Refusal : String) : IPCB_Board;
Begin
    Result := ResolvePCBBoard(ExtractJsonValue(Params, 'board_path'));
    Refusal := '';
    If Result = Nil Then
        Refusal := BuildErrorResponse(RequestId, 'NO_PCB',
            'No board open at that path, and none focused');
End;

Function PCB_GetLayerStackup(Params : String; RequestId : String) : String;
Var
    Board : IPCB_Board;
    LayerStack : IPCB_LayerStack_V7;
    LayerObj : IPCB_LayerObject_V7;
    JsonItems, LayerName, DielectricType : String;
    First : Boolean;
    Count, LayerNum : Integer;
    CopperThickMils, DielectricHeightMils, DielectricConst : Double;
Begin
    Board := GetPCBBoardAnywhere(0);
    If Board = Nil Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NO_PCB', 'No PCB document is active');
        Exit;
    End;

    LayerStack := Board.LayerStack_V7;
    If LayerStack = Nil Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NO_STACKUP', 'Could not access layer stack');
        Exit;
    End;

    JsonItems := '';
    First := True;
    Count := 0;

    LayerObj := LayerStack.FirstLayer;
    While LayerObj <> Nil Do
    Begin
        If Not First Then JsonItems := JsonItems + ',';
        First := False;

        Try LayerName := LayerObj.Name; Except LayerName := 'Unknown'; End;
        { The layer's identity whatever its name: 1 top, 2..31 mid,     }
        { 32 bottom, 39..54 internal planes. An OutJob's Gerber layer   }
        { set is keyed on it, not on the name a user gave the layer.    }
        LayerNum := 0;
        Try LayerNum := LayerObj.LayerID; Except End;

        // Copper thickness
        CopperThickMils := 0;
        Try CopperThickMils := LayerObj.CopperThickness / 10000; Except End;

        // Dielectric info
        DielectricType := 'none';
        DielectricHeightMils := 0;
        DielectricConst := 0;
        Try
            If LayerObj.Dielectric.DielectricType <> eNoDielectric Then
            Begin
                If LayerObj.Dielectric.DielectricType = eCore Then DielectricType := 'Core'
                Else If LayerObj.Dielectric.DielectricType = ePrePreg Then DielectricType := 'PrePreg'
                Else If LayerObj.Dielectric.DielectricType = eSurfaceMaterial Then DielectricType := 'SurfaceMaterial'
                Else DielectricType := 'Other';
                DielectricHeightMils := LayerObj.Dielectric.DielectricHeight / 10000;
                DielectricConst := LayerObj.Dielectric.DielectricConstant;
            End;
        Except
        End;

        JsonItems := JsonItems + '{"name":"' + EscapeJsonString(LayerName) + '",'
            + '"order":' + IntToStr(Count + 1) + ','
            + '"layer_id":' + IntToStr(LayerNum) + ','
            + '"copper_thickness_mils":' + FloatToJsonStr(CopperThickMils) + ','
            + '"dielectric_type":"' + EscapeJsonString(DielectricType) + '",'
            + '"dielectric_height_mils":' + FloatToJsonStr(DielectricHeightMils) + ','
            + '"dielectric_constant":' + FloatToJsonStr(DielectricConst) + '}';
        Inc(Count);
        LayerObj := LayerStack.NextLayer(LayerObj);
    End;

    Result := BuildSuccessResponse(RequestId,
        '{"layers":[' + JsonItems + '],"layer_count":' + IntToStr(Count) + ','
        + '"board_name":"' + EscapeJsonString(ExtractFileName(Board.FileName)) + '"}');
End;

Function LvNextItem(Var Rest : String) : String;
Var
    C : Integer;
Begin
    C := Pos(',', Rest);
    If C > 0 Then
    Begin
        Result := Trim(Copy(Rest, 1, C - 1));
        Rest := Copy(Rest, C + 1, Length(Rest));
    End
    Else
    Begin
        Result := Trim(Rest);
        Rest := '';
    End;
End;

Function LvPcbLibInFront(Dummy : Integer) : Boolean;
Var
    Workspace : IWorkspace;
    Doc : IDocument;
    Kind : String;
Begin
    Kind := '';
    Workspace := Nil;
    Try Workspace := GetWorkspace; Except Workspace := Nil; End;
    If Workspace <> Nil Then
    Begin
        Doc := Nil;
        Try Doc := Workspace.DM_FocusedDocument; Except Doc := Nil; End;
        If Doc <> Nil Then
            Try Kind := UpperCase(Doc.DM_DocumentKind); Except Kind := ''; End;
    End;
    Result := Kind = 'PCBLIB';
End;

Function LiIsPlane(Lyr : TLayer) : Boolean;
Begin
    Result := (Lyr >= eInternalPlane1) And (Lyr <= eInternalPlane16);
End;

Function LiUserName(LayerStack : IPCB_LayerStack_V7; Lyr : TLayer) : String;
Var
    Obj : IPCB_LayerObject_V7;
Begin
    Result := '';
    If LayerStack = Nil Then Exit;
    Obj := Nil;
    Try Obj := LayerStack.LayerObject_V7[Lyr]; Except Obj := Nil; End;
    If Obj <> Nil Then
        Try Result := Obj.Name; Except Result := ''; End;
End;

Function LiUsed(Board : IPCB_Board; Lyr : TLayer) : Boolean;
Begin
    Result := False;
    Try Result := Board.LayerIsUsed[Lyr]; Except Result := False; End;
End;

Function LiLayerFields(Board : IPCB_Board; LayerStack : IPCB_LayerStack_V7;
    Lyr : TLayer) : String;
Var
    Token : String;
Begin
    Token := '';
    Try Token := Layer2String(Lyr); Except Token := ''; End;
    Result := '"id":' + IntToStr(Lyr) + ','
        + '"token":"' + EscapeJsonString(Token) + '",'
        + '"layer":"' + EscapeJsonString(LayerDisplayName(Lyr)) + '",'
        + '"name":"' + EscapeJsonString(LiUserName(LayerStack, Lyr)) + '",'
        + '"plane":' + BoolToJsonStr(LiIsPlane(Lyr)) + ','
        + '"used":' + BoolToJsonStr(LiUsed(Board, Lyr));
End;

Function LiNameJson(Board : IPCB_Board; LayerStack : IPCB_LayerStack_V7;
    Name : String) : String;
Var
    Lyr : TLayer;
    Token, Wanted : String;
    Matches : Boolean;
Begin
    Lyr := eNoLayer;
    Try Lyr := String2Layer(Name); Except Lyr := eNoLayer; End;
    Result := '{"asked":"' + EscapeJsonString(Name) + '",';
    If Lyr = eNoLayer Then
    Begin
        Result := Result + '"id":' + IntToStr(Lyr) + ',"unknown":true}';
        Exit;
    End;
    Token := '';
    Try Token := Layer2String(Lyr); Except Token := ''; End;
    Wanted := NormalizeLayerName(Name);
    Matches := (Wanted = NormalizeLayerName(Token))
        Or (Wanted = NormalizeLayerName(LayerDisplayName(Lyr)))
        Or (Wanted = NormalizeLayerName(LiUserName(LayerStack, Lyr)));
    Result := Result + '"unknown":false,"matches":' + BoolToJsonStr(Matches) + ','
        + LiLayerFields(Board, LayerStack, Lyr) + '}';
End;

Function PCB_LayerInfo(Params : String; RequestId : String) : String;
Var
    PcbLib : IPCB_Library;
    Board : IPCB_Board;
    LayerStack : IPCB_LayerStack_V7;
    Iter : IPCB_LayerObjectIterator;
    Lyr : TLayer;
    N, SignalCount, Count, Planes : Integer;
    Rest, Item, Electrical, Named, UsedList, UsedTail, SignalJson, BoardFile : String;
    More : Boolean;
Begin
    { A library in front: its own board, the footprint being edited, and    }
    { never another open board, also when the library cannot be had.       }
    PcbLib := Nil;
    Board := Nil;
    If LvPcbLibInFront(0) Then
    Begin
        Try PcbLib := PCBServer.GetCurrentPCBLibrary; Except PcbLib := Nil; End;
        If PcbLib <> Nil Then
            Try Board := PcbLib.Board; Except Board := Nil; End;
    End
    Else
        Board := GetPCBBoardAnywhere(0);
    If Board = Nil Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NO_PCB',
            'No PCB document or PCB library is active');
        Exit;
    End;
    LayerStack := Nil;
    Try LayerStack := Board.LayerStack_V7; Except LayerStack := Nil; End;

    SignalCount := -1;
    If LayerStack <> Nil Then
        Try SignalCount := LayerStack.SignalLayerCount; Except SignalCount := -1; End;
    If SignalCount < 0 Then SignalJson := 'null'
    Else SignalJson := IntToStr(SignalCount);

    { The electrical layers in the order the iterator hands them out. The   }
    { iterator is a plain interface with no Destroy: nothing to give back.  }
    Electrical := '';
    Count := 0;
    Planes := 0;
    Iter := Nil;
    Try Iter := Board.ElectricalLayerIterator; Except Iter := Nil; End;
    If Iter <> Nil Then
    Begin
        Try
            Iter.SetBeforeFirst;
            More := Iter.Next;
            While More And (Count < 1024) Do
            Begin
                Lyr := Iter.Layer;
                If Electrical <> '' Then Electrical := Electrical + ',';
                Electrical := Electrical + '{' + LiLayerFields(Board, LayerStack, Lyr) + '}';
                Inc(Count);
                If LiIsPlane(Lyr) Then Inc(Planes);
                More := Iter.Next;
            End;
        Except
            { the layers read so far stand }
        End;
        Iter := Nil;
    End;

    Named := '';
    Rest := ExtractJsonValue(Params, 'names');
    While Rest <> '' Do
    Begin
        Item := LvNextItem(Rest);
        If Item = '' Then Continue;
        If Named <> '' Then Named := Named + ',';
        Named := Named + LiNameJson(Board, LayerStack, Item);
    End;

    { Only the layers something sits on, so the reply stays small: the     }
    { legacy range as pcb.layer_view lists it, then every mechanical layer  }
    { from 17 up, enabled or not (a disabled layer can still hold objects). }
    UsedTail := '';
    If LowerCase(Trim(ExtractJsonValue(Params, 'used_layers'))) = 'true' Then
    Begin
        UsedList := '';
        For Lyr := eTopLayer To eMultiLayer Do
        Begin
            If GetLayerString(Lyr) = 'Unknown' Then Continue;
            If Not LiUsed(Board, Lyr) Then Continue;
            If UsedList <> '' Then UsedList := UsedList + ',';
            UsedList := UsedList + '{' + LiLayerFields(Board, LayerStack, Lyr) + '}';
        End;
        For N := 17 To 1024 Do
        Begin
            Lyr := MechLayerFromNumber(N);
            If Lyr = eNoLayer Then Break;
            If Not LiUsed(Board, Lyr) Then Continue;
            If UsedList <> '' Then UsedList := UsedList + ',';
            UsedList := UsedList + '{' + LiLayerFields(Board, LayerStack, Lyr) + '}';
        End;
        UsedTail := ',"used_layers":[' + UsedList + ']';
    End;

    BoardFile := '';
    Try BoardFile := Board.FileName; Except BoardFile := ''; End;
    Result := BuildSuccessResponse(RequestId, '{'
        + '"board_path":"' + EscapeJsonString(BoardFile) + '",'
        + '"library":' + BoolToJsonStr(PcbLib <> Nil) + ','
        + '"signal_layer_count":' + SignalJson + ','
        + '"electrical_layer_count":' + IntToStr(Count) + ','
        + '"plane_layer_count":' + IntToStr(Planes) + ','
        + '"electrical_layers":[' + Electrical + '],'
        + '"names":[' + Named + ']'
        + UsedTail + '}');
End;

Function GeoMapBoard(Params : String; Var Why : String) : IPCB_Board;
Var
    Path, Got : String;
Begin
    Result := Nil;
    Why := '';
    Path := ExtractJsonValue(Params, 'board_path');
    If Path = '' Then
    Begin
        Result := GetPCBBoardForMutation(Why);
        Exit;
    End;
    Result := ResolvePCBBoard(Path);
    Got := '';
    If Result <> Nil Then
    Begin
        Try Got := Result.FileName; Except Got := ''; End;
    End;
    If UpperCase(Got) <> UpperCase(Path) Then
    Begin
        Result := Nil;
        Why := 'board_path ' + Path + ' did not open as the active board';
        If Got <> '' Then Why := Why + ' (got ' + Got + ')';
        Why := Why + '; nothing was read or changed.';
    End;
End;

Function PCB_PlaceVias(Params : String; RequestId : String) : String;
Var
    BoardRefusal : String;
    Board : IPCB_Board;
    Via : IPCB_Via;
    ViasStr, ViaStr, Remaining, Token, BadLayers, BadNets : String;
    PipePos, CommaPos, Placed, Failed, FieldIdx : Integer;
    VX, VY, VSize, VHole : Double;
    LowLayer, HighLayer : TLayer;
    FoundNet, LastNet : IPCB_Net;
    F0, F1, F2, F3, F4, F5, F6 : String;
    LayerCache, LastNetName : String;
Begin
    { board_path names the board to place on: taken by its path, and     }
    { refused when it is not open, whatever another session has in front. }
    { Through StackBoard: a direct call into Main from here stopped this   }
    { unit loading (2026-11-05), as LookupLibComponent did Generic's.      }
    Board := StackBoard(Params, RequestId, BoardRefusal);
    If Board = Nil Then
    Begin
        Result := BoardRefusal;
        Exit;
    End;

    ViasStr := ExtractJsonValue(Params, 'vias');
    If ViasStr = '' Then
    Begin
        Result := BuildErrorResponse(RequestId, 'MISSING_PARAM', 'vias parameter required');
        Exit;
    End;

    Placed := 0;
    Failed := 0;
    BadLayers := '';
    BadNets := '';
    Remaining := ViasStr;
    { One lookup per name per call: see PCB_PlaceTracks. }
    LayerCache := '';
    LastNetName := '';
    LastNet := Nil;

    PcbBeginEdit(0);
    Try
        While Length(Remaining) > 0 Do
        Begin
            PipePos := Pos('|', Remaining);
            If PipePos = 0 Then
            Begin
                ViaStr := Remaining;
                Remaining := '';
            End
            Else
            Begin
                ViaStr := Copy(Remaining, 1, PipePos - 1);
                Remaining := Copy(Remaining, PipePos + 1, Length(Remaining));
            End;

            If ViaStr = '' Then Continue;

            F0 := '';
            F1 := '';
            F2 := '';
            F3 := '';
            F4 := '';
            F5 := '';
            F6 := '';
            FieldIdx := 0;
            While (ViaStr <> '') And (FieldIdx <= 6) Do
            Begin
                CommaPos := Pos(',', ViaStr);
                If CommaPos = 0 Then
                Begin
                    Token := ViaStr;
                    ViaStr := '';
                End
                Else
                Begin
                    Token := Copy(ViaStr, 1, CommaPos - 1);
                    ViaStr := Copy(ViaStr, CommaPos + 1, Length(ViaStr));
                End;
                Case FieldIdx Of
                    0: F0 := Token;
                    1: F1 := Token;
                    2: F2 := Token;
                    3: F3 := Token;
                    4: F4 := Token;
                    5: F5 := Token;
                    6: F6 := Token;
                End;
                Inc(FieldIdx);
            End;

            VX := StrToFloatDef(F0, 0);
            VY := StrToFloatDef(F1, 0);
            VSize := StrToFloatDef(F2, 50);
            VHole := StrToFloatDef(F3, 28);

            If F4 = '' Then LowLayer := eTopLayer
            Else LowLayer := ResolveLayerIdCached(Board, F4, LayerCache);
            If F5 = '' Then HighLayer := eBottomLayer
            Else HighLayer := ResolveLayerIdCached(Board, F5, LayerCache);
            If (LowLayer = eNoLayer) Or (HighLayer = eNoLayer) Then
            Begin
                Inc(Failed);
                If BadLayers = '' Then
                Begin
                    BadLayers := F4 + '/' + F5;
                End
                Else
                Begin
                    If Pos(F4 + '/' + F5, BadLayers) = 0 Then
                        BadLayers := BadLayers + ', ' + F4 + '/' + F5;
                End;
                Continue;
            End;

            { A net the board does not have: skipped and named, as a layer is. }
            FoundNet := Nil;
            If F6 <> '' Then
            Begin
                If F6 <> LastNetName Then
                Begin
                    LastNet := FindNetByName(Board, F6);
                    LastNetName := F6;
                End;
                FoundNet := LastNet;
                If FoundNet = Nil Then
                Begin
                    Inc(Failed);
                    If BadNets = '' Then BadNets := F6
                    Else If Pos(F6, BadNets) = 0 Then
                        BadNets := BadNets + ', ' + F6;
                    Continue;
                End;
            End;

            Via := PCBServer.PCBObjectFactory(eViaObject, eNoDimension, eCreate_Default);
            If Via = Nil Then
            Begin
                Inc(Failed);
                Continue;
            End;

            Via.x := MilsToCoordF(VX);
            Via.y := MilsToCoordF(VY);
            Via.Size := MilsToCoordF(VSize);
            Via.HoleSize := MilsToCoordF(VHole);
            Via.LowLayer := LowLayer;
            Via.HighLayer := HighLayer;

            If FoundNet <> Nil Then
                BindPrimitiveToNet(FoundNet, Via);

            Board.AddPCBObject(Via);
            Inc(Placed);
        End;
        PCBServer.SendMessageToRobots(Board.I_ObjectAddress, c_Broadcast,
            PCBM_BoardRegisteration, c_NoEventData);
    Finally
        PcbEndEdit(0);
    End;

    MarkDocDirtyByPath(Board.FileName);

    Result := BuildSuccessResponse(RequestId,
        '{"placed":' + IntToStr(Placed) + ','
        + '"failed":' + IntToStr(Failed) + ','
        + '"unknown_layers":"' + EscapeJsonString(BadLayers) + '",'
        + '"unknown_nets":"' + EscapeJsonString(BadNets) + '"}');
End;

Function PCB_GetDiffPairRules(Params : String; RequestId : String) : String;
Var
    Board : IPCB_Board;
    Iterator : IPCB_BoardIterator;
    Rule : IPCB_Rule;
    JsonItems : String;
    First : Boolean;
    Count : Integer;
Begin
    Board := GetPCBBoardAnywhere(0);
    If Board = Nil Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NO_PCB', 'No PCB document is active');
        Exit;
    End;

    JsonItems := '';
    First := True;
    Count := 0;

    Iterator := Board.BoardIterator_Create;
    Iterator.AddFilter_ObjectSet(MkSet(eRuleObject));
    Iterator.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
    Iterator.AddFilter_Method(eProcessAll);

    Rule := Iterator.FirstPCBObject;
    While Rule <> Nil Do
    Begin
        If Rule.RuleKind = eRule_DifferentialPairsRouting Then
        Begin
            If Not First Then JsonItems := JsonItems + ',';
            First := False;
            JsonItems := JsonItems + '{"name":"' + EscapeJsonString(Rule.Name) + '",'
                + '"enabled":' + BoolToJsonStr(Rule.Enabled) + ','
                + '"scope_1":"' + EscapeJsonString(Rule.Scope1Expression) + '",'
                + '"scope_2":"' + EscapeJsonString(Rule.Scope2Expression) + '",'
                + '"comment":"' + EscapeJsonString(Rule.Comment) + '",'
                + '"descriptor":"' + EscapeJsonString(Rule.Descriptor) + '"}';
            Inc(Count);
        End;
        Rule := Iterator.NextPCBObject;
    End;
    Board.BoardIterator_Destroy(Iterator);

    Result := BuildSuccessResponse(RequestId,
        '{"diff_pair_rules":[' + JsonItems + '],"count":' + IntToStr(Count) + '}');
End;

Procedure ReanalyzeConnectedNets(Board : IPCB_Board);
Var
    Iter : IPCB_BoardIterator;
    Conn : IPCB_Connection;
    Net : IPCB_Net;
    Names : TStringList;
    I : Integer;
Begin
    Names := TStringList.Create;
    Iter := Board.BoardIterator_Create;
    Try
        Iter.AddFilter_ObjectSet(MkSet(eConnectionObject));
        Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Iter.AddFilter_Method(eProcessAll);
        Conn := Iter.FirstPCBObject;
        While Conn <> Nil Do
        Begin
            Try
                If Conn.Net <> Nil Then
                Begin
                    If Names.IndexOf(Conn.Net.Name) < 0 Then Names.Add(Conn.Net.Name);
                End;
            Except End;
            Conn := Iter.NextPCBObject;
        End;
    Finally
        Board.BoardIterator_Destroy(Iter);
    End;
    For I := 0 To Names.Count - 1 Do
    Begin
        Net := FindNetByName(Board, Names[I]);
        If Net <> Nil Then Board.AnalyzeNet(Net);
    End;
    Names.Free;
End;

Function PCB_GetUnroutedNets(Params : String; RequestId : String) : String;
Var
    Board : IPCB_Board;
    Iterator : IPCB_BoardIterator;
    Obj : IPCB_Primitive;
    JsonItems, NetName, CountStr : String;
    FinalResp : String;
    First : Boolean;
    Count, I, FoundIdx, NewCount : Integer;
    { Heap-allocated parallel lists. Function-local `Array[0..N] Of T`     }
    { where T is any type (String, Integer, ...) silently corrupts this    }
    { function's return slot in DelphiScript - both array-of-string AND   }
    { array-of-int trigger it, the originally-documented narrower theory   }
    { was wrong. See [[delphiscript_fixed_string_array_bug]].              }
    NetNames, NetCounts : TStringList;
    Reanalyze : Boolean;
Begin
    Board := GetPCBBoardAnywhere(0);
    If Board = Nil Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NO_PCB', 'No PCB document is active');
        Exit;
    End;
    Reanalyze := LowerCase(ExtractJsonValue(Params, 'reanalyze')) = 'true';
    If Reanalyze Then ReanalyzeConnectedNets(Board);

    NetNames := TStringList.Create;
    NetCounts := TStringList.Create;
    Try
        Count := 0;

        Iterator := Board.BoardIterator_Create;
        Iterator.AddFilter_ObjectSet(MkSet(eTrackObject, eViaObject, ePadObject,
            eComponentObject, eFillObject, eTextObject, ePolyObject, eConnectionObject));
        Iterator.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Iterator.AddFilter_Method(eProcessAll);

        Obj := Iterator.FirstPCBObject;
        While Obj <> Nil Do
        Begin
            If Obj.ObjectId = eConnectionObject Then
            Begin
                NetName := '';
                Try
                    If Obj.Net <> Nil Then NetName := Obj.Net.Name;
                Except End;

                FoundIdx := NetNames.IndexOf(NetName);
                If FoundIdx >= 0 Then
                Begin
                    NewCount := StrToIntDef(NetCounts[FoundIdx], 0) + 1;
                    NetCounts[FoundIdx] := IntToStr(NewCount);
                End
                Else
                Begin
                    NetNames.Add(NetName);
                    NetCounts.Add('1');
                End;

                Inc(Count);
            End;
            Obj := Iterator.NextPCBObject;
        End;
        Board.BoardIterator_Destroy(Iterator);

        JsonItems := '';
        First := True;
        For I := 0 To NetNames.Count - 1 Do
        Begin
            If Not First Then JsonItems := JsonItems + ',';
            First := False;
            CountStr := NetCounts[I];
            JsonItems := JsonItems + '{"net":"' + EscapeJsonString(NetNames[I]) + '",'
                + '"unrouted_connections":' + CountStr + '}';
        End;

        FinalResp := BuildSuccessResponse(RequestId,
            '{"unrouted_nets":[' + JsonItems + '],"net_count":' + IntToStr(NetNames.Count)
            + ',"total_unrouted":' + IntToStr(Count)
            + ',"reanalyzed":' + BoolToJsonStr(Reanalyze) + '}');
        Result := FinalResp;
    Finally
        NetCounts.Free;
        NetNames.Free;
    End;
End;

Function ConnectedCopperIsCopper(Prim : IPCB_Primitive) : Boolean;
Var
    Rgn : IPCB_Region;
Begin
    Result := PcbCheckIsCopper(Prim);
    If Not Result Then Exit;
    If Prim.ObjectId = eRegionObject Then
    Begin
        Rgn := Prim;
        Result := Rgn.Kind = eRegionKind_Copper;
    End;
End;

Function ConnectedCopperTouch(Board : IPCB_Board; A, B : IPCB_Primitive) : Boolean;
Begin
    Result := False;
    If Not (PcbCheckSpansLayers(A) Or PcbCheckSpansLayers(B) Or (A.Layer = B.Layer)) Then Exit;
    Try Result := Board.PrimPrimDistance(A, B) = 0; Except Result := False; End;
End;

Function ConnectedCopperKind(Prim : IPCB_Primitive) : String;
Begin
    Result := '';
    If Prim.ObjectId = eTrackObject Then Result := 'track'
    Else If Prim.ObjectId = eArcObject Then Result := 'arc'
    Else If Prim.ObjectId = eViaObject Then Result := 'via'
    Else If Prim.ObjectId = ePadObject Then Result := 'pad'
    Else If Prim.ObjectId = eFillObject Then Result := 'fill'
    Else If Prim.ObjectId = eRegionObject Then Result := 'region';
End;

Function PCB_ConnectedCopper(Params : String; RequestId : String) : String;
Var
    Board : IPCB_Board;
    Sp : IPCB_SpatialIterator;
    P, Q, Seed : IPCB_Primitive;
    Matches, Queue : TInterfaceList;
    Seen, Nets : TStringList;
    R : TCoordRect;
    Net : IPCB_Net;
    TypeStr, FilterStr, Key, KindName, NetName, NetRows, ObjRows : String;
    T, Head, MaxN, I, T0, NTrack, NArc, NVia, NPad, NFill, NRegion, NSelected : Integer;
    Gap : TCoord;
    Capped, WasOff, WithObjects, DoSelect : Boolean;
Begin
    Board := GetPCBBoardAnywhere(0);
    If Board = Nil Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NO_PCB', 'No PCB document is active');
        Exit;
    End;
    TypeStr := Trim(ExtractJsonValue(Params, 'object_type'));
    FilterStr := ExtractJsonValue(Params, 'filter');
    If TypeStr = '' Then
    Begin
        Result := BuildErrorResponse(RequestId, 'MISSING_PARAM', 'object_type names the seed');
        Exit;
    End;
    T := ObjectTypeFromStringPCB(TypeStr);
    If T = -1 Then
    Begin
        Result := BuildErrorResponse(RequestId, 'INVALID_TYPE', 'Unknown object type: ' + TypeStr);
        Exit;
    End;
    MaxN := StrToIntDef(ExtractJsonValue(Params, 'max'), 20000);
    If MaxN < 1 Then
    Begin
        Result := BuildErrorResponse(RequestId, 'INVALID_PARAMETER', 'max must be at least 1');
        Exit;
    End;
    WithObjects := ExtractJsonValue(Params, 'include_objects') = 'true';
    DoSelect := ExtractJsonValue(Params, 'select') = 'true';

    Matches := TInterfaceList.Create;
    CollectPCBMatches(Board, T, FilterStr, 1, Matches);
    If Matches.Count = 0 Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NOT_FOUND', 'The seed matched nothing: ' + TypeStr + ' ' + FilterStr);
        Exit;
    End;
    Seed := Matches.Items[0];
    If Not ConnectedCopperIsCopper(Seed) Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NOT_COPPER', 'The seed is not copper on a signal layer');
        Exit;
    End;

    Gap := MilsToCoordF(0.5);
    T0 := GetTickCount;
    Capped := False;
    Queue := TInterfaceList.Create;
    Seen := TStringList.Create;
    Nets := TStringList.Create;
    Try
        Seen.Sorted := True;
        Seen.Duplicates := dupIgnore;
        Nets.Sorted := True;
        Nets.Duplicates := dupIgnore;
        Queue.Add(Seed);
        Seen.Add(IntToStr(Seed.I_ObjectAddress));
        Head := 0;
        While (Head < Queue.Count) And Not Capped Do
        Begin
            P := Queue.Items[Head];
            Inc(Head);
            R := P.BoundingRectangle;
            Sp := Board.SpatialIterator_Create;
            Try
                Sp.AddFilter_ObjectSet(MkSet(eTrackObject, eArcObject, eViaObject, ePadObject, eFillObject, eRegionObject));
                Sp.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
                Sp.AddFilter_Area(R.Left - Gap, R.Bottom - Gap, R.Right + Gap, R.Top + Gap);
                Q := Sp.FirstPCBObject;
                While Q <> Nil Do
                Begin
                    If ConnectedCopperIsCopper(Q) Then
                    Begin
                        Key := IntToStr(Q.I_ObjectAddress);
                        If Seen.IndexOf(Key) < 0 Then
                            If ConnectedCopperTouch(Board, P, Q) Then
                            Begin
                                If Queue.Count >= MaxN Then
                                    Capped := True
                                Else
                                Begin
                                    Seen.Add(Key);
                                    Queue.Add(Q);
                                End;
                            End;
                    End;
                    Q := Sp.NextPCBObject;
                End;
            Finally
                Board.SpatialIterator_Destroy(Sp);
            End;
        End;
        T0 := GetTickCount - T0;

        NTrack := 0; NArc := 0; NVia := 0; NPad := 0; NFill := 0; NRegion := 0;
        ObjRows := '';
        For I := 0 To Queue.Count - 1 Do
        Begin
            Q := Queue.Items[I];
            KindName := ConnectedCopperKind(Q);
            If KindName = 'track' Then Inc(NTrack)
            Else If KindName = 'arc' Then Inc(NArc)
            Else If KindName = 'via' Then Inc(NVia)
            Else If KindName = 'pad' Then Inc(NPad)
            Else If KindName = 'fill' Then Inc(NFill)
            Else If KindName = 'region' Then Inc(NRegion);
            NetName := '';
            Try
                Net := Q.Net;
                If Net <> Nil Then NetName := Net.Name;
            Except
            End;
            If NetName = '' Then NetName := '(no net)';
            Nets.Add(NetName);
            If WithObjects Then
            Begin
                R := Q.BoundingRectangle;
                If ObjRows <> '' Then ObjRows := ObjRows + ',';
                ObjRows := ObjRows + '{' + JsonStr('kind', KindName) + ','
                    + JsonStr('layer', LayerDisplayName(Q.Layer)) + ',' + JsonStr('net', NetName) + ','
                    + JsonFloat('left', CoordToMilsF(R.Left)) + ',' + JsonFloat('bottom', CoordToMilsF(R.Bottom)) + ','
                    + JsonFloat('right', CoordToMilsF(R.Right)) + ',' + JsonFloat('top', CoordToMilsF(R.Top)) + '}';
            End;
        End;
        NetRows := '';
        For I := 0 To Nets.Count - 1 Do
        Begin
            If NetRows <> '' Then NetRows := NetRows + ',';
            NetRows := NetRows + '"' + EscapeJsonString(Nets.Strings[I]) + '"';
        End;

        NSelected := 0;
        If DoSelect Then
        Begin
            { The Selection Filter refuses Selected := True, silently, for every   }
            { object kind it has switched off; it is switched off for the run and  }
            { put back whatever happens.                                           }
            WasOff := PcbSelectFilterOff(Board);
            Try
                Board.SelectedObjects_BeginUpdate;
                If ExtractJsonValue(Params, 'clear_selection') = 'true' Then
                    Try Board.SelectedObjects_Clear; Except End;
                For I := 0 To Queue.Count - 1 Do
                Begin
                    Q := Queue.Items[I];
                    Q.Selected := True;
                End;
                Board.SelectedObjects_EndUpdate;
                For I := 0 To Queue.Count - 1 Do
                Begin
                    Q := Queue.Items[I];
                    If Q.Selected Then Inc(NSelected);
                End;
            Finally
                PcbSelectFilterRestore(Board, WasOff);
            End;
            Try Board.ViewManager_FullUpdate; Except End;
        End;

        Result := '{' + JsonInt('total', Queue.Count) + ','
            + JsonInt('tracks', NTrack) + ',' + JsonInt('arcs', NArc) + ',' + JsonInt('vias', NVia) + ','
            + JsonInt('pads', NPad) + ',' + JsonInt('fills', NFill) + ',' + JsonInt('regions', NRegion) + ','
            + '"nets":[' + NetRows + '],' + JsonInt('ms', T0) + ',' + JsonBool('capped', Capped);
        If DoSelect Then Result := Result + ',' + JsonInt('selected', NSelected);
        If WithObjects Then Result := Result + ',"objects":[' + ObjRows + ']';
        Result := BuildSuccessResponse(RequestId, Result + '}');
    Finally
        Seen.Free;
        Nets.Free;
    End;
End;

Function PCB_GetRoomRules(Params : String; RequestId : String) : String;
Var
    Board : IPCB_Board;
    Iterator : IPCB_BoardIterator;
    Rule : IPCB_Rule;
    Room : IPCB_ConfinementConstraint;
    JsonItems, KindStr : String;
    BR : TCoordRect;
    BL, BB, BRt, BT : TCoord;
    First : Boolean;
    Count : Integer;
Begin
    Board := GetPCBBoardAnywhere(0);
    If Board = Nil Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NO_PCB', 'No PCB document is active');
        Exit;
    End;

    JsonItems := '';
    First := True;
    Count := 0;

    Iterator := Board.BoardIterator_Create;
    Iterator.AddFilter_ObjectSet(MkSet(eRuleObject));
    Iterator.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
    Iterator.AddFilter_Method(eProcessAll);

    Rule := Iterator.FirstPCBObject;
    While Rule <> Nil Do
    Begin
        If Rule.RuleKind = eRule_ConfinementConstraint Then
        Begin
            If Not First Then JsonItems := JsonItems + ',';
            First := False;

            { BoundingRect / Kind / Comment etc. live on IPCB_ConfinementConstraint, }
            { not on the base IPCB_Rule. Narrow the typed reference before reading. }
            Room := Rule;
            { Plain locals: when the read fails on the first room BR was }
            { never assigned, and a field write on such a record stops   }
            { the script past any Try.                                   }
            BL := 0; BB := 0; BRt := 0; BT := 0;
            Try
                BR := Room.BoundingRect;
                BL := BR.Left; BB := BR.Bottom; BRt := BR.Right; BT := BR.Top;
            Except End;

            Try
                If Room.Kind = eConfineIn Then KindStr := 'ConfineIn'
                Else KindStr := 'ConfineOut';
            Except KindStr := 'Unknown'; End;

            JsonItems := JsonItems + '{"name":"' + EscapeJsonString(Rule.Name) + '",'
                + '"enabled":' + BoolToJsonStr(Rule.Enabled) + ','
                + '"kind":"' + EscapeJsonString(KindStr) + '",'
                + '"scope_1":"' + EscapeJsonString(Rule.Scope1Expression) + '",'
                + '"comment":"' + EscapeJsonString(Rule.Comment) + '",'
                + '"x1":' + FloatToJsonStr(CoordToMilsF(BL)) + ','
                + '"y1":' + FloatToJsonStr(CoordToMilsF(BB)) + ','
                + '"x2":' + FloatToJsonStr(CoordToMilsF(BRt)) + ','
                + '"y2":' + FloatToJsonStr(CoordToMilsF(BT)) + '}';
            Inc(Count);
        End;
        Rule := Iterator.NextPCBObject;
    End;
    Board.BoardIterator_Destroy(Iterator);

    Result := BuildSuccessResponse(RequestId,
        '{"room_rules":[' + JsonItems + '],"count":' + IntToStr(Count) + '}');
End;

Function PCB_FocusBoard(Params : String; RequestId : String) : String;
Var
    Board : IPCB_Board;
    BoardPathStr, Front : String;
    ServerDoc : IServerDocument;
Begin
    BoardPathStr := ExtractJsonValue(Params, 'board_path');
    Board := ResolvePCBBoard(BoardPathStr);
    If Board = Nil Then
    Begin
        If BoardPathStr = '' Then
            Result := BuildErrorResponse(RequestId, 'NO_PCB', 'No PCB document is open')
        Else
            Result := BuildErrorResponse(RequestId, 'NO_PCB', BoardPathStr
                + ' is not a board that is loaded, in an open project or on disk, '
                + 'or did not come to the front; nothing was opened in its place');
        Exit;
    End;
    { With no path the board came from GetPCBBoardAnywhere, which puts the }
    { previous view back, so it is shown here and the front one checked.   }
    ServerDoc := Nil;
    Try ServerDoc := Client.GetDocumentByPath(Board.FileName); Except ServerDoc := Nil; End;
    If ServerDoc <> Nil Then
        Try Client.ShowDocument(ServerDoc); Except End;
    Front := FrontPCBBoardPath(0);
    If UpperCase(Front) <> UpperCase(Board.FileName) Then
    Begin
        Result := BuildErrorResponse(RequestId, 'FOCUS_FAILED',
            Board.FileName + ' did not come to the front (in front: '
            + Front + ')');
        Exit;
    End;
    Result := BuildSuccessResponse(RequestId,
        '{"focused":true,"board":"' + EscapeJsonString(Board.FileName) + '"}');
End;

Function PCB_GetDifferentialPairs(Params : String; RequestId : String) : String;

    Function NetLengthMils(Net : IPCB_Net) : Double;
    Var
        GrIter : IPCB_GroupIterator;
        Prim : IPCB_Primitive;
        Track : IPCB_Track;
        Arc : IPCB_Arc;
        Total : Double;
        Dx, Dy : Double;
        SweepDeg : Double;
    Begin
        Total := 0;
        If Net = Nil Then
        Begin
            Result := 0;
            Exit;
        End;
        GrIter := Net.GroupIterator_Create;
        Try
            GrIter.AddFilter_ObjectSet(MkSet(eTrackObject, eArcObject));
            GrIter.AddFilter_IPCB_LayerSet(LayerSet.SignalLayers);
            Prim := GrIter.FirstPCBObject;
            While Prim <> Nil Do
            Begin
                Try
                    If Prim.ObjectId = eTrackObject Then
                    Begin
                        Track := Prim;
                        Dx := CoordToMilsF(Track.X2 - Track.X1);
                        Dy := CoordToMilsF(Track.Y2 - Track.Y1);
                        Total := Total + Sqrt(Dx * Dx + Dy * Dy);
                    End
                    Else If Prim.ObjectId = eArcObject Then
                    Begin
                        Arc := Prim;
                        SweepDeg := Abs(Arc.EndAngle - Arc.StartAngle);
                        If SweepDeg > 360 Then SweepDeg := SweepDeg - 360;
                        Total := Total + (SweepDeg / 360.0) * 2.0 * 3.14159265358979 *
                                          CoordToMilsF(Arc.Radius);
                    End;
                Except End;
                Prim := GrIter.NextPCBObject;
            End;
        Finally
            Net.GroupIterator_Destroy(GrIter);
        End;
        Result := Total;
    End;

Var
    Board : IPCB_Board;
    Iter : IPCB_BoardIterator;
    Pair : IPCB_DifferentialPair;
    PosLen, NegLen, Skew : Double;
    PosName, NegName, PairName : String;
    Items, Entry : String;
    First, BothRouted : Boolean;
    Count : Integer;
Begin
    Board := GetPCBBoardAnywhere(0);
    If Board = Nil Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NO_BOARD',
            'No PCB document focused');
        Exit;
    End;

    Items := '';
    First := True;
    Count := 0;

    Iter := Board.BoardIterator_Create;
    Try
        Iter.AddFilter_ObjectSet(MkSet(eDifferentialPairObject));
        Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Iter.AddFilter_Method(eProcessAll);
        Pair := Iter.FirstPCBObject;
        While Pair <> Nil Do
        Begin
            Try
                Inc(Count);
                PairName := '';
                Try PairName := Pair.Name; Except End;
                PosName := '';
                NegName := '';
                Try
                    If Pair.PositiveNet <> Nil Then PosName := Pair.PositiveNet.Name;
                Except End;
                Try
                    If Pair.NegativeNet <> Nil Then NegName := Pair.NegativeNet.Name;
                Except End;
                PosLen := NetLengthMils(Pair.PositiveNet);
                NegLen := NetLengthMils(Pair.NegativeNet);
                Skew := Abs(PosLen - NegLen);
                BothRouted := (PosLen > 0) And (NegLen > 0);

                If Not First Then Items := Items + ',';
                First := False;
                Entry :=
                    JsonStr('name', PairName) + ',' +
                    JsonStr('positive_net', PosName) + ',' +
                    JsonStr('negative_net', NegName) + ',' +
                    JsonFloat('pos_length_mils', PosLen) + ',' +
                    JsonFloat('neg_length_mils', NegLen) + ',' +
                    JsonFloat('skew_mils', Skew) + ',' +
                    JsonBool('both_routed', BothRouted);
                Items := Items + JsonObj(Entry);
            Except End;
            Pair := Iter.NextPCBObject;
        End;
    Finally
        Board.BoardIterator_Destroy(Iter);
    End;

    Result := BuildSuccessResponse(RequestId,
        JsonObj(
            JsonInt('count', Count) + ',' +
            JsonRaw('pairs', '[' + Items + ']')
        ));
End;

Function FindPCBComponentByDesignator(Board : IPCB_Board; Desig : String) : IPCB_Component;
Var
    Iter : IPCB_BoardIterator;
    Comp : IPCB_Component;
    NameStr : String;
Begin
    Result := Nil;
    { Altium's own lookup first (Board.GetPcbComponentByRefDes),              }
    { kept only when its designator matches; the board walk below stays for   }
    { a build or a board where it answers nothing.                            }
    Comp := Nil;
    Try Comp := Board.GetPcbComponentByRefDes(Desig); Except Comp := Nil; End;
    If Comp <> Nil Then
    Begin
        NameStr := '';
        Try NameStr := Comp.Name.Text; Except End;
        If NameStr = Desig Then
        Begin
            Result := Comp;
            Exit;
        End;
    End;
    Iter := Board.BoardIterator_Create;
    Iter.AddFilter_ObjectSet(MkSet(eComponentObject));
    Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
    Iter.AddFilter_Method(eProcessAll);
    Comp := Iter.FirstPCBObject;
    While Comp <> Nil Do
    Begin
        NameStr := '';
        Try NameStr := Comp.Name.Text; Except End;
        If NameStr = Desig Then
        Begin
            Result := Comp;
            Break;
        End;
        Comp := Iter.NextPCBObject;
    End;
    Board.BoardIterator_Destroy(Iter);
End;

Function PadOfComponent(Comp : IPCB_Component; PadName : String) : IPCB_Pad;
Var
    GrpIter : IPCB_GroupIterator;
    Pad : IPCB_Pad;
Begin
    Result := Nil;
    GrpIter := Comp.GroupIterator_Create;
    Try
        GrpIter.AddFilter_ObjectSet(MkSet(ePadObject));
        Pad := GrpIter.FirstPCBObject;
        While Pad <> Nil Do
        Begin
            If UpperCase(Pad.Name) = UpperCase(PadName) Then
            Begin
                Result := Pad;
                Break;
            End;
            Pad := GrpIter.NextPCBObject;
        End;
    Finally
        Comp.GroupIterator_Destroy(GrpIter);
    End;
End;

Function ResolveRuleObject(Board : IPCB_Board; Spec : String;
    Var Problem : String) : IPCB_Primitive;
Var
    Comp : IPCB_Component;
    Net : IPCB_Net;
    Desig, PadName : String;
    Dot : Integer;
Begin
    Result := Nil;
    Problem := '';
    Spec := Trim(Spec);
    If Spec = '' Then
    Begin
        Problem := 'empty object';
        Exit;
    End;
    If LowerCase(Copy(Spec, 1, 4)) = 'net:' Then
    Begin
        Net := FindNetByName(Board, Copy(Spec, 5, Length(Spec)));
        If Net = Nil Then Problem := 'no net named ' + Copy(Spec, 5, Length(Spec))
        Else Result := Net;
        Exit;
    End;
    Dot := Pos('.', Spec);
    If Dot > 0 Then
    Begin
        Desig := Copy(Spec, 1, Dot - 1);
        PadName := Copy(Spec, Dot + 1, Length(Spec));
    End
    Else
    Begin
        Desig := Spec;
        PadName := '';
    End;
    Comp := FindPCBComponentByDesignator(Board, Desig);
    If Comp = Nil Then
    Begin
        Problem := 'no component ' + Desig;
        Exit;
    End;
    If PadName = '' Then
    Begin
        Result := Comp;
        Exit;
    End;
    Result := PadOfComponent(Comp, PadName);
    If Result = Nil Then Problem := Desig + ' has no pad ' + PadName;
End;

Function RuleSummaryJson(Rule : IPCB_Rule) : String;
Var
    Name, S1, S2, Descr : String;
    Kind, Prio : Integer;
    Enabled : Boolean;
Begin
    Name := ''; S1 := ''; S2 := ''; Descr := '';
    Kind := -1; Prio := -1; Enabled := False;
    Try Name := Rule.Name; Except End;
    Try Kind := Rule.RuleKind; Except End;
    Try Prio := Rule.Priority; Except End;
    Try Enabled := Rule.Enabled; Except End;
    Try S1 := Rule.Scope1Expression; Except End;
    Try S2 := Rule.Scope2Expression; Except End;
    Try Descr := Rule.Descriptor; Except End;
    Result := JsonObj(JsonStr('name', Name) + ','
        + JsonInt('kind', Kind) + ','
        + JsonInt('priority', Prio) + ','
        + JsonBool('enabled', Enabled) + ','
        + JsonStr('scope1', S1) + ','
        + JsonStr('scope2', S2) + ','
        + JsonStr('descriptor', Descr));
End;

Function PCB_FindDominantRule(Params : String; RequestId : String) : String;
Var
    Board : IPCB_Board;
    Spec1, Spec2, RuleName, Problem : String;
    P1, P2 : IPCB_Primitive;
    Named, Rule : IPCB_Rule;
    Kind : Integer;
Begin
    Spec1 := ExtractJsonValue(Params, 'object1');
    Spec2 := ExtractJsonValue(Params, 'object2');
    RuleName := ExtractJsonValue(Params, 'rule_name');
    Kind := StrToIntDef(ExtractJsonValue(Params, 'rule_kind'), -1);
    Board := GetPCBBoardAnywhere(0);
    If Board = Nil Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NO_PCB', 'No PCB document is active');
        Exit;
    End;
    If RuleName <> '' Then
    Begin
        Named := PCB_FindRuleByName(Board, RuleName);
        If Named = Nil Then
        Begin
            Result := BuildErrorResponse(RequestId, 'NO_RULE', 'No rule named ' + RuleName);
            Exit;
        End;
        Kind := Named.RuleKind;
    End;
    If Kind < 0 Then
    Begin
        Result := BuildErrorResponse(RequestId, 'MISSING_PARAM',
            'give rule_kind, or rule_name of a rule of the kind wanted');
        Exit;
    End;
    P1 := ResolveRuleObject(Board, Spec1, Problem);
    If P1 = Nil Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NO_OBJECT', 'object1: ' + Problem);
        Exit;
    End;
    P2 := Nil;
    If Spec2 <> '' Then
    Begin
        P2 := ResolveRuleObject(Board, Spec2, Problem);
        If P2 = Nil Then
        Begin
            Result := BuildErrorResponse(RequestId, 'NO_OBJECT', 'object2: ' + Problem);
            Exit;
        End;
    End;
    Rule := Nil;
    If P2 = Nil Then
        Rule := Board.FindDominantRuleForObject(P1, Kind)
    Else
        Rule := Board.FindDominantRuleForObjectPair(P1, P2, Kind);
    If Rule = Nil Then
        Result := BuildSuccessResponse(RequestId, JsonObj(
            JsonInt('rule_kind', Kind) + ',' + JsonBool('found', False)))
    Else
        Result := BuildSuccessResponse(RequestId, JsonObj(
            JsonInt('rule_kind', Kind) + ',' + JsonBool('found', True) + ','
            + JsonRaw('rule', RuleSummaryJson(Rule))));
End;

Function DrillPairJson(Pair : IPCB_DrillLayerPair; PairIdx : Integer) : String;
Var
    Low, High : Integer;
    Back, Drawing, Guide : Boolean;
    Descr : String;
Begin
    Low := 0; High := 0; Back := False; Drawing := False; Guide := False; Descr := '';
    Try Low := Pair.LowLayer; Except End;
    Try High := Pair.HighLayer; Except End;
    Try Back := Pair.IsBackdrill; Except End;
    Try Drawing := Pair.PlotDrillDrawing; Except End;
    Try Guide := Pair.PlotDrillGuide; Except End;
    Try Descr := Pair.Description; Except End;
    Result := JsonObj(JsonInt('index', PairIdx) + ','
        + JsonStr('low_layer', LayerDisplayName(Low)) + ','
        + JsonStr('high_layer', LayerDisplayName(High)) + ','
        + JsonStr('description', Descr) + ','
        + JsonBool('backdrill', Back) + ','
        + JsonBool('plot_drill_drawing', Drawing) + ','
        + JsonBool('plot_drill_guide', Guide));
End;

Function PCB_GetDrillPairs(Params : String; RequestId : String) : String;
Var
    Board : IPCB_Board;
    Pair : IPCB_DrillLayerPair;
    I, Count : Integer;
    Items : String;
Begin
    Board := GetPCBBoardAnywhere(0);
    If Board = Nil Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NO_PCB', 'No PCB document is active');
        Exit;
    End;
    Count := Board.DrillLayerPairsCount;
    Items := '';
    For I := 0 To Count - 1 Do
    Begin
        Pair := Nil;
        Try Pair := Board.LayerPair[I]; Except Pair := Nil; End;
        If Pair = Nil Then Continue;
        If Items <> '' Then Items := Items + ',';
        Items := Items + DrillPairJson(Pair, I);
    End;
    Result := BuildSuccessResponse(RequestId, JsonObj(
        JsonInt('count', Count) + ',' + JsonRaw('pairs', '[' + Items + ']')));
End;

Function LmShapeName(S : Integer) : String;
Var
    Name : String;
Begin
    Name := 'round';
    If S = eRectangular Then Name := 'rect';
    If S = eOctagonal Then Name := 'octagon';
    If S = eRoundedRectangular Then Name := 'roundrect';
    If ShapeIsCustom(S) Then Name := 'custom';
    Result := Name;
End;

Function LmContourPts(Contour : IPCB_Contour) : String;
Var
    K, N : Integer;
    S : String;
Begin
    S := '';
    N := 0;
    Try N := Contour.Count; Except N := 0; End;
    For K := 1 To N Do
    Begin
        If S <> '' Then S := S + ',';
        S := S + '[' + IntToStr(Contour.X[K]) + ',' + IntToStr(Contour.Y[K]) + ']';
    End;
    Result := '[' + S + ']';
End;

Function LmRegionShape(Region : IPCB_Region) : String;
Var
    Contour : IPCB_Contour;
    H, N : Integer;
    Outer, Holes, Body, Shape : String;
    HasArc : Boolean;
Begin
    Outer := '[]';
    Contour := Nil;
    Try Contour := Region.MainContour; Except Contour := Nil; End;
    If Contour <> Nil Then Outer := LmContourPts(Contour);
    Holes := '';
    N := 0;
    Try N := Region.HoleCount; Except N := 0; End;
    For H := 0 To N - 1 Do
    Begin
        Contour := Nil;
        Try Contour := Region.Holes[H]; Except Contour := Nil; End;
        If Contour <> Nil Then
        Begin
            If Holes <> '' Then Holes := Holes + ',';
            Holes := Holes + LmContourPts(Contour);
        End;
    End;
    Body := '"pts":' + Outer + ',"holes":[' + Holes + ']';
    { A region with true arcs also carries its shape (#119): [x, y, sweep] }
    { per vertex, the points form pcb_place_region takes; pts is the       }
    { flattened outline.                                                   }
    Shape := RegionShapeJson(Region, 1.0, 0, 0, HasArc);
    If HasArc Then Body := Body + ',"shape":' + Shape;
    Result := Body;
End;

Function LmOwner(Prim : IPCB_Primitive) : String;
Var
    Name : String;
Begin
    Name := '';
    Try
        If Prim.InComponent Then Name := Prim.Component.Name.Text;
    Except
        Name := '';
    End;
    Result := Name;
End;

Function LmNetName(Prim : IPCB_Primitive) : String;
Var
    Name : String;
Begin
    Name := '';
    Try
        If Prim.Net <> Nil Then Name := Prim.Net.Name;
    Except
        Name := '';
    End;
    Result := Name;
End;

Function LmBoardSection(Board : IPCB_Board) : String;
Var
    Outline : IPCB_BoardOutline;
    Seg : TPolySegment;
    LayerStack : IPCB_LayerStack_V7;
    LayerObj : IPCB_LayerObject_V7;
    Iter : IPCB_BoardIterator;
    GIter : IPCB_GroupIterator;
    Split : IPCB_SplitPlane;
    Region : IPCB_Region;
    I, Num, KindId, Order : Integer;
    Lyr : TLayer;
    OutlineJson, LayersJson, MechJson, Kind, Body : String;
    SplitsJson, SplitNet, Regions : String;
    Enabled : Boolean;
Begin
    OutlineJson := '';
    Outline := Board.BoardOutline;
    If Outline <> Nil Then
    Begin
        { A read never rebuilds the outline: on a rigid-flex board the rebuild  }
        { remade the board regions from the outline alone, one region with no  }
        { split or bend lines, and a save kept the loss (#544).                 }
        For I := 0 To Outline.PointCount - 1 Do
        Begin
            Seg := Outline.Segments[I];
            If OutlineJson <> '' Then OutlineJson := OutlineJson + ',';
            If Seg.Kind = ePolySegmentLine Then
            Begin
                OutlineJson := OutlineJson + '[' + IntToStr(Seg.vx) + ','
                    + IntToStr(Seg.vy) + ']';
            End
            Else
            Begin
                OutlineJson := OutlineJson + '[' + IntToStr(Seg.vx) + ','
                    + IntToStr(Seg.vy) + ',' + IntToStr(Seg.cx) + ','
                    + IntToStr(Seg.cy) + ',' + IntToStr(Seg.Radius) + ','
                    + FloatToJsonStr(Seg.Angle1) + ','
                    + FloatToJsonStr(Seg.Angle2) + ']';
            End;
        End;
    End;

    { Copper layers in stack order, top first. A plane carries its net. }
    LayersJson := '';
    LayerStack := Nil;
    Try LayerStack := Board.LayerStack_V7; Except LayerStack := Nil; End;
    Order := 0;
    If LayerStack <> Nil Then
    Begin
        LayerObj := LayerStack.FirstLayer;
        While LayerObj <> Nil Do
        Begin
            Lyr := LayerObj.LayerID;
            Kind := 'signal';
            If (Lyr >= eInternalPlane1) And (Lyr <= eInternalPlane16) Then
                Kind := 'plane';
            { NO NET HERE. LayerObj.Net faulted live as an undeclared     }
            { identifier (2026-09-24, on the first board with planes), and }
            { Try/Except cannot catch that. A plane's net comes from its   }
            { split plane objects below, the way Altium's own HyperLynx    }
            { exporter reads it.                                          }
            If LayersJson <> '' Then LayersJson := LayersJson + ',';
            LayersJson := LayersJson + '{"id":"' + EscapeJsonString(LayerDisplayName(Lyr))
                + '","name":"' + EscapeJsonString(LayerObj.Name)
                + '","kind":"' + Kind
                + '","order":' + IntToStr(Order)
                + ',"copper":' + IntToStr(LayerObj.CopperThickness) + '}';
            Inc(Order);
            LayerObj := LayerStack.NextLayer(LayerObj);
        End;
    End;

    { Enabled mechanical layers and what each is FOR. The courtyard is }
    { found by its kind here, not guessed from a layer name.             }
    MechJson := '';
    If LayerStack <> Nil Then
    Begin
        For Num := 1 To MechScanLimit Do
        Begin
            Lyr := MechLayerFromNumber(Num);
            If Lyr = eNoLayer Then Continue;
            LayerObj := Nil;
            Try LayerObj := LayerStack.LayerObject_V7[Lyr]; Except LayerObj := Nil; End;
            If LayerObj = Nil Then Continue;
            Enabled := False;
            Try Enabled := LayerObj.MechanicalLayerEnabled; Except Enabled := False; End;
            If Not Enabled Then Continue;
            KindId := ReadMechKind(LayerObj);
            If MechJson <> '' Then MechJson := MechJson + ',';
            MechJson := MechJson + '{"id":"' + EscapeJsonString(LayerDisplayName(Lyr))
                + '","name":"' + EscapeJsonString(LayerObj.Name)
                + '","kind":"' + EscapeJsonString(MechKindToString(KindId)) + '"}';
        End;
    End;

    { Split planes: every region of every internal plane, with its net. A }
    { plane that is one net is one split plane covering the layer.        }
    { Read as Altium's HyperLynx exporter reads them: the typed local      }
    { assigned straight from the iterator, regions from its own group.     }
    SplitsJson := '';
    Iter := Board.BoardIterator_Create;
    Try
        Iter.AddFilter_ObjectSet(MkSet(eSplitPlaneObject));
        Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Iter.AddFilter_Method(eProcessAll);
        Split := Iter.FirstPCBObject;
        While Split <> Nil Do
        Begin
            SplitNet := '';
            If Split.Net <> Nil Then SplitNet := Split.Net.Name;
            Regions := '';
            GIter := Split.GroupIterator_Create;
            Try
                GIter.AddFilter_ObjectSet(MkSet(eRegionObject));
                Region := GIter.FirstPCBObject;
                While Region <> Nil Do
                Begin
                    If Regions <> '' Then Regions := Regions + ',';
                    Regions := Regions + '{' + LmRegionShape(Region) + '}';
                    Region := GIter.NextPCBObject;
                End;
            Finally
                Split.GroupIterator_Destroy(GIter);
            End;
            If SplitsJson <> '' Then SplitsJson := SplitsJson + ',';
            SplitsJson := SplitsJson + '{"layer":"' + LayerDisplayName(Split.Layer)
                + '","net":"' + EscapeJsonString(SplitNet)
                + '","regions":[' + Regions + ']}';
            Split := Iter.NextPCBObject;
        End;
    Finally
        Board.BoardIterator_Destroy(Iter);
    End;

    Body := '"file":"' + EscapeJsonString(Board.FileName) + '"'
        + ',"origin":[' + IntToStr(Board.XOrigin) + ',' + IntToStr(Board.YOrigin) + ']'
        + ',"outline":[' + OutlineJson + ']'
        + ',"layers":[' + LayersJson + ']'
        + ',"mech_layers":[' + MechJson + ']'
        + ',"split_planes":[' + SplitsJson + ']';
    Result := Body;
End;

Function LmJoinPieces(Pieces : TStringList) : String;
Var
    Cur, Nxt : TStringList;
    R, I, N : Integer;
Begin
    Cur := TStringList.Create;
    N := Pieces.Count;
    For I := 0 To N - 1 Do Cur.Add(Pieces[I]);
    For R := 1 To 30 Do
    Begin
        N := Cur.Count;
        If N <= 1 Then Break;
        Nxt := TStringList.Create;
        I := 0;
        While I < N Do
        Begin
            If I + 1 < N Then Nxt.Add(Cur[I] + ',' + Cur[I + 1])
            Else Nxt.Add(Cur[I]);
            I := I + 2;
        End;
        Cur.Free;
        Cur := Nxt;
    End;
    Result := '';
    If Cur.Count > 0 Then Result := Cur[0];
    Cur.Free;
End;

Function LmLayerNameCached(Lyr : TLayer; Keys : TStringList; Names : TStringList) : String;
Var
    K : Integer;
Begin
    K := Keys.IndexOf(IntToStr(Lyr));
    If K >= 0 Then
    Begin
        Result := Names[K];
        Exit;
    End;
    Result := LayerDisplayName(Lyr);
    Keys.Add(IntToStr(Lyr));
    Names.Add(Result);
End;

Function LmComponentsSection(Board : IPCB_Board) : String;
Var
    Iter : IPCB_BoardIterator;
    GIter : IPCB_GroupIterator;
    Comp : IPCB_Component;
    Child : IPCB_Primitive;
    Body : IPCB_ComponentBody;
    Track : IPCB_Track;
    Arc : IPCB_Arc;
    Region : IPCB_Region;
    BR : TCoordRect;
    Items, Prims, Bodies, LayerName, Entry : String;
    Locked : Boolean;
    Overall, Standoff : Integer;
    Pieces, LayerKeys, LayerNames : TStringList;
    LyrKey : String;
    K : Integer;
Begin
    Items := '';
    Pieces := TStringList.Create;
    LayerKeys := TStringList.Create;
    LayerNames := TStringList.Create;
    Iter := Board.BoardIterator_Create;
    Try
        Iter.AddFilter_ObjectSet(MkSet(eComponentObject));
        Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Iter.AddFilter_Method(eProcessAll);
        Comp := Iter.FirstPCBObject;
        While Comp <> Nil Do
        Begin
            Locked := False;
            Try Locked := Not Comp.Moveable; Except Locked := False; End;

            { Everything the footprint draws on mechanical layers (the     }
            { courtyard, the assembly outline) and every 3D body. Copper  }
            { and silkscreen are read elsewhere.                           }
            { Bodies from their own iterator, the typed local assigned   }
            { straight from it, the way the footprint height sweep reads }
            { them.                                                       }
            Bodies := '';
            GIter := Comp.GroupIterator_Create;
            Try
                GIter.AddFilter_ObjectSet(MkSet(eComponentBodyObject));
                Body := GIter.FirstPCBObject;
                While Body <> Nil Do
                Begin
                    LayerName := '';
                    Try LayerName := LayerDisplayName(Body.Layer); Except LayerName := ''; End;
                    Overall := 0;
                    Standoff := 0;
                    Try Overall := Body.OverallHeight; Except Overall := 0; End;
                    Try Standoff := Body.StandoffHeight; Except Standoff := 0; End;
                    BR := Body.BoundingRectangle;
                    If Bodies <> '' Then Bodies := Bodies + ',';
                    Bodies := Bodies + '{"layer":"' + EscapeJsonString(LayerName)
                        + '","bbox":[' + IntToStr(BR.X1) + ',' + IntToStr(BR.Y1)
                        + ',' + IntToStr(BR.X2) + ',' + IntToStr(BR.Y2)
                        + '],"height":' + IntToStr(Overall)
                        + ',"standoff":' + IntToStr(Standoff) + '}';
                    Body := GIter.NextPCBObject;
                End;
            Finally
                Comp.GroupIterator_Destroy(GIter);
            End;

            Prims := '';
            GIter := Comp.GroupIterator_Create;
            Try
                GIter.AddFilter_ObjectSet(MkSet(eTrackObject, eArcObject,
                    eRegionObject));
                Child := GIter.FirstPCBObject;
                While Child <> Nil Do
                Begin
                    { Named once per layer: a footprint has many children, }
                    { and only its mechanical ones are kept.                }
                    LayerName := '';
                    Try
                        LyrKey := IntToStr(Child.Layer);
                        K := LayerKeys.IndexOf(LyrKey);
                        If K >= 0 Then LayerName := LayerNames[K]
                        Else
                        Begin
                            LayerName := LayerDisplayName(Child.Layer);
                            LayerKeys.Add(LyrKey);
                            LayerNames.Add(LayerName);
                        End;
                    Except
                        LayerName := '';
                    End;
                    If Copy(LayerName, 1, 10) = 'Mechanical' Then
                    Begin
                        Entry := '';
                        If Child.ObjectId = eTrackObject Then
                        Begin
                            Track := Child;
                            Entry := '{"t":[' + IntToStr(Track.X1) + ',' + IntToStr(Track.Y1)
                                + ',' + IntToStr(Track.X2) + ',' + IntToStr(Track.Y2)
                                + ',' + IntToStr(Track.Width) + ']';
                        End;
                        If Child.ObjectId = eArcObject Then
                        Begin
                            Arc := Child;
                            Entry := '{"a":[' + IntToStr(Arc.XCenter) + ',' + IntToStr(Arc.YCenter)
                                + ',' + IntToStr(Arc.Radius) + ',' + FloatToJsonStr(Arc.StartAngle)
                                + ',' + FloatToJsonStr(Arc.EndAngle) + ',' + IntToStr(Arc.LineWidth) + ']';
                        End;
                        If Child.ObjectId = eRegionObject Then
                        Begin
                            Region := Child;
                            Entry := '{' + LmRegionShape(Region);
                        End;
                        If Entry <> '' Then
                        Begin
                            If Prims <> '' Then Prims := Prims + ',';
                            Prims := Prims + Entry + ',"layer":"' + EscapeJsonString(LayerName) + '"}';
                        End;
                    End;
                    Child := GIter.NextPCBObject;
                End;
            Finally
                Comp.GroupIterator_Destroy(GIter);
            End;

            BR := Comp.BoundingRectangle;
            Entry := '{"ref":"' + EscapeJsonString(Comp.Name.Text)
                + '","footprint":"' + EscapeJsonString(Comp.Pattern)
                + '","comment":"' + EscapeJsonString(Comp.Comment.Text)
                + '","x":' + IntToStr(Comp.X) + ',"y":' + IntToStr(Comp.Y)
                + ',"rotation":' + FloatToJsonStr(Comp.Rotation)
                + ',"layer":"' + EscapeJsonString(LayerDisplayName(Comp.Layer))
                + '","locked":' + BoolToJsonStr(Locked)
                + ',"height":' + IntToStr(Comp.Height)
                + ',"bbox":[' + IntToStr(BR.X1) + ',' + IntToStr(BR.Y1) + ','
                + IntToStr(BR.X2) + ',' + IntToStr(BR.Y2) + ']'
                + ',"mech":[' + Prims + '],"bodies":[' + Bodies + ']}';
            Pieces.Add(Entry);
            Comp := Iter.NextPCBObject;
        End;
    Finally
        Board.BoardIterator_Destroy(Iter);
    End;
    Items := LmJoinPieces(Pieces);
    Pieces.Free;
    LayerKeys.Free;
    LayerNames.Free;
    Entry := '"components":[' + Items + ']';
    Result := Entry;
End;

Function LmMaskJson(Obj : IPCB_Primitive) : String;
Var
    Cache : TPadCache;
    TentTop, TentBot, FromHole : Boolean;
    Manual : String;
    Bottom : Integer;
Begin
    TentTop := False;
    TentBot := False;
    FromHole := False;
    Try TentTop := Obj.GetState_IsTenting_Top; Except TentTop := False; End;
    Try TentBot := Obj.GetState_IsTenting_Bottom; Except TentBot := False; End;
    Try FromHole := Obj.SolderMaskExpansionFromHoleEdge; Except FromHole := False; End;
    Manual := 'null';
    Try
        Cache := Obj.GetState_Cache;
        If Cache.SolderMaskExpansionValid = eCacheManual Then
        Begin
            Bottom := Cache.SolderMaskExpansion;
            If Cache.UseSeparateExpansions Then Bottom := Cache.SolderMaskBottomExpansion;
            Manual := '[' + IntToStr(Cache.SolderMaskExpansion) + ',' + IntToStr(Bottom) + ']';
        End;
    Except Manual := 'null'; End;
    Result := ',"tent":[' + BoolToJsonStr(TentTop) + ',' + BoolToJsonStr(TentBot)
        + '],"from_hole":' + BoolToJsonStr(FromHole) + ',"mask":' + Manual;
End;

Function LmPadsSection(Board : IPCB_Board; Offset : Integer; Limit : Integer) : String;
Var
    Iter : IPCB_BoardIterator;
    Pad : IPCB_Pad;
    LayerStack : IPCB_LayerStack_V7;
    LayerObj : IPCB_LayerObject_V7;
    SigLayers : TStringList;
    Lyr : TLayer;
    Idx, Emitted, I : Integer;
    Items, Copper, HoleStr, Mode, Body : String;
    More, Simple : Boolean;
    Pieces : TStringList;
Begin
    Items := '';
    Pieces := TStringList.Create;
    Idx := 0;
    Emitted := 0;
    More := False;
    SigLayers := TStringList.Create;
    Try
        { The signal layers a through-hole pad has copper on. Planes are  }
        { left out: a plane connects through its relief or clearance      }
        { rules, not through pad copper.                                   }
        LayerStack := Nil;
        Try LayerStack := Board.LayerStack_V7; Except LayerStack := Nil; End;
        If LayerStack <> Nil Then
        Begin
            LayerObj := LayerStack.FirstLayer;
            While LayerObj <> Nil Do
            Begin
                Lyr := LayerObj.LayerID;
                If (Lyr >= eTopLayer) And (Lyr <= eBottomLayer) Then
                    SigLayers.Add(IntToStr(Lyr));
                LayerObj := LayerStack.NextLayer(LayerObj);
            End;
        End;

        Iter := Board.BoardIterator_Create;
        Try
            Iter.AddFilter_ObjectSet(MkSet(ePadObject));
            Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
            Iter.AddFilter_Method(eProcessAll);
            Pad := Iter.FirstPCBObject;
            While Pad <> Nil Do
            Begin
                If Idx >= Offset Then
                Begin
                    If Emitted >= Limit Then
                    Begin
                        More := True;
                        Break;
                    End;
                    { Per copper layer: the stack arrays, read for every   }
                    { layer whatever the pad mode, as Altium's own          }
                    { FormatPaintBrush does. Top, mid and bottom follow as  }
                    { the fallback the client uses for a simple pad.        }
                    Copper := '';
                    If Pad.Layer = eMultiLayer Then
                    Begin
                        For I := 0 To SigLayers.Count - 1 Do
                        Begin
                            Lyr := StrToIntDef(SigLayers[I], 0);
                            If Copper <> '' Then Copper := Copper + ',';
                            { The last flag: Altium removed this layer's    }
                            { unconnected pad, leaving only the barrel.     }
                            Copper := Copper + '["' + LayerDisplayName(Lyr) + '","'
                                + LmShapeName(Pad.StackShapeOnLayer[Lyr]) + '",'
                                + IntToStr(Pad.XStackSizeOnLayer[Lyr]) + ','
                                + IntToStr(Pad.YStackSizeOnLayer[Lyr]) + ','
                                + IntToStr(Pad.StackCRPctOnLayer[Lyr]) + ','
                                + IntToStr(Pad.XPadOffset[Lyr]) + ','
                                + IntToStr(Pad.YPadOffset[Lyr]) + ','
                                + BoolToJsonStr(Pad.IsPadRemoved(Lyr)) + ']';
                        End;
                    End
                    Else
                    Begin
                        Lyr := Pad.Layer;
                        Copper := '["' + LayerDisplayName(Lyr) + '","'
                            + LmShapeName(Pad.StackShapeOnLayer[Lyr]) + '",'
                            + IntToStr(Pad.XStackSizeOnLayer[Lyr]) + ','
                            + IntToStr(Pad.YStackSizeOnLayer[Lyr]) + ','
                            + IntToStr(Pad.StackCRPctOnLayer[Lyr]) + ','
                            + IntToStr(Pad.XPadOffset[Lyr]) + ','
                            + IntToStr(Pad.YPadOffset[Lyr]) + ']';
                    End;

                    HoleStr := 'round';
                    If Pad.HoleType = eSquareHole Then HoleStr := 'square';
                    If Pad.HoleType = eSlotHole Then HoleStr := 'slot';
                    Simple := (Pad.Mode = ePadMode_Simple);
                    Mode := IntToStr(Pad.Mode);

                    Pieces.Add('{"comp":"' + EscapeJsonString(LmOwner(Pad))
                        + '","name":"' + EscapeJsonString(Pad.Name)
                        + '","x":' + IntToStr(Pad.X) + ',"y":' + IntToStr(Pad.Y)
                        + ',"rotation":' + FloatToJsonStr(Pad.Rotation)
                        + ',"layer":"' + LayerDisplayName(Pad.Layer)
                        + '","net":"' + EscapeJsonString(LmNetName(Pad))
                        + '","mode":' + Mode + ',"simple":' + BoolToJsonStr(Simple)
                        + ',"top":["' + LmShapeName(Pad.TopShape) + '",'
                        + IntToStr(Pad.TopXSize) + ',' + IntToStr(Pad.TopYSize) + ']'
                        + ',"mid":["' + LmShapeName(Pad.MidShape) + '",'
                        + IntToStr(Pad.MidXSize) + ',' + IntToStr(Pad.MidYSize) + ']'
                        + ',"bot":["' + LmShapeName(Pad.BotShape) + '",'
                        + IntToStr(Pad.BotXSize) + ',' + IntToStr(Pad.BotYSize) + ']'
                        + ',"copper":[' + Copper + ']'
                        + ',"hole":' + IntToStr(Pad.HoleSize)
                        + ',"hole_type":"' + HoleStr
                        + '","hole_width":' + IntToStr(Pad.HoleWidth)
                        + ',"hole_rotation":' + FloatToJsonStr(Pad.HoleRotation)
                        + ',"plated":' + BoolToJsonStr(Pad.Plated) + LmMaskJson(Pad) + '}');
                    Inc(Emitted);
                End;
                Inc(Idx);
                Pad := Iter.NextPCBObject;
            End;
        Finally
            Board.BoardIterator_Destroy(Iter);
        End;
    Finally
        SigLayers.Free;
    End;
    Items := LmJoinPieces(Pieces);
    Pieces.Free;
    Body := '"pads":[' + Items + '],"offset":' + IntToStr(Offset)
        + ',"count":' + IntToStr(Emitted) + ',"more":' + BoolToJsonStr(More);
    Result := Body;
End;

Procedure LmTrace(Line : String);
Var
    F : TextFile;
    TracePath : String;
Begin
    Try
        TracePath := WorkspaceDir + 'eda_ai_layout_trace.log';
        AssignFile(F, TracePath);
        If FileExists(TracePath) Then Append(F) Else Rewrite(F);
        Try
            WriteLn(F, Line);
        Finally
            CloseFile(F);
        End;
    Except
        // Tracing must never break the read it traces
    End;
End;

Function LmNextKind(Var Rest : String) : String;
Var
    C : Integer;
Begin
    C := Pos(',', Rest);
    If C > 0 Then
    Begin
        Result := Trim(Copy(Rest, 1, C - 1));
        Rest := Copy(Rest, C + 1, Length(Rest));
    End
    Else
    Begin
        Result := Trim(Rest);
        Rest := '';
    End;
End;

Function LmCopperKindKnown(Kind : String) : Boolean;
Begin
    Result := (Kind = 'track') Or (Kind = 'arc') Or (Kind = 'via')
        Or (Kind = 'region') Or (Kind = 'fill') Or (Kind = 'polygon')
        Or (Kind = 'grouped');
End;

Function LmRegionShapeFast(Region : IPCB_Region) : String;
Var
    Seg : TPolySegment;
    Contour : IPCB_Contour;
    I, N, H, NH, Ix, Iy : Integer;
    Pts, Holes : String;
    HasArc : Boolean;
Begin
    N := 0;
    Try N := Region.ShapeSegmentCount; Except N := 0; End;
    If N <= 0 Then
    Begin
        Result := LmRegionShape(Region);
        Exit;
    End;
    Pts := '';
    HasArc := False;
    Try
        For I := 0 To N - 1 Do
        Begin
            Seg := Region.ShapeSegments(I);
            If Seg.Kind <> ePolySegmentLine Then
            Begin
                HasArc := True;
                Break;
            End;
            Ix := Seg.vx;
            Iy := Seg.vy;
            If Pts <> '' Then Pts := Pts + ',';
            Pts := Pts + '[' + IntToStr(Ix) + ',' + IntToStr(Iy) + ']';
        End;
    Except
        HasArc := True;
    End;
    If HasArc Then
    Begin
        Result := LmRegionShape(Region);
        Exit;
    End;
    Holes := '';
    NH := 0;
    Try NH := Region.HoleCount; Except NH := 0; End;
    For H := 0 To NH - 1 Do
    Begin
        Contour := Nil;
        Try Contour := Region.Holes[H]; Except Contour := Nil; End;
        If Contour <> Nil Then
        Begin
            If Holes <> '' Then Holes := Holes + ',';
            Holes := Holes + LmContourPts(Contour);
        End;
    End;
    Result := '"pts":[' + Pts + '],"holes":[' + Holes + ']';
End;

Function LmCopperSection(Board : IPCB_Board; Offset : Integer; Limit : Integer;
    Trace : Boolean; Kinds : String; OnLayer : TLayer; SelectedOnly : Boolean) : String;
Var
    Iter : IPCB_BoardIterator;
    Obj : IPCB_Primitive;
    Track : IPCB_Track;
    Arc : IPCB_Arc;
    Via : IPCB_Via;
    Region : IPCB_Region;
    Fill : IPCB_Fill;
    Poly : IPCB_Polygon;
    PourOwner : IPCB_Polygon;
    Seg : TPolySegment;
    LayerStack : IPCB_LayerStack_V7;
    LayerObj : IPCB_LayerObject_V7;
    SigLayers : TStringList;
    Lyr : TLayer;
    Idx, Emitted, I : Integer;
    Items, Entry, Common, PolyPts, Body, OwnerName, OwnerNet, OwnerName2, Sizes : String;
    More, Keepout, InPoly, Wanted, Wide : Boolean;
    OneLayer : IPCB_LayerSet;
    Passes : TStringList;
    P : Integer;
    Rest, Kind : String;
    Oid, K : Integer;
    LayerKeys, LayerNames, CommonKeys, Commons, Pieces : TStringList;
    CKey, NetName, Chunk : String;
    NetObj : IPCB_Net;
    InChunk : Integer;
    SamePour, WantGrouped : Boolean;
    Grp : IPCB_Group;
    GIter : IPCB_GroupIterator;
    PourAddr, LastPourAddr : Integer;
    PourLayer, LastPourLayer : TLayer;
    LastPourCommon : String;
Begin
    Items := '';
    Chunk := '';
    InChunk := 0;
    Pieces := TStringList.Create;
    LayerKeys := TStringList.Create;
    LayerNames := TStringList.Create;
    CommonKeys := TStringList.Create;
    Commons := TStringList.Create;
    LastPourAddr := 0;
    LastPourLayer := eNoLayer;
    LastPourCommon := '';
    Idx := 0;
    Emitted := 0;
    More := False;
    { Signal layers, for a via's size on each layer it spans. }
    SigLayers := TStringList.Create;
    LayerStack := Nil;
    Try LayerStack := Board.LayerStack_V7; Except LayerStack := Nil; End;
    If LayerStack <> Nil Then
    Begin
        LayerObj := LayerStack.FirstLayer;
        While LayerObj <> Nil Do
        Begin
            Lyr := LayerObj.LayerID;
            If (Lyr >= eTopLayer) And (Lyr <= eBottomLayer) Then
                SigLayers.Add(IntToStr(Lyr));
            LayerObj := LayerStack.NextLayer(LayerObj);
        End;
    End;
    If Trace Then LmTrace('copper offset=' + IntToStr(Offset) + ' limit=' + IntToStr(Limit));
    { One pass per kind asked for, in the order given; no kinds is ONE pass  }
    { over every kind, so the unnarrowed read keeps its order and paging.    }
    Passes := TStringList.Create;
    Rest := Kinds;
    WantGrouped := False;
    While Rest <> '' Do
    Begin
        Kind := LmNextKind(Rest);
        If Kind = 'grouped' Then WantGrouped := True
        Else If Kind <> '' Then Passes.Add(Kind);
    End;
    If Passes.Count = 0 Then
        If Not WantGrouped Then Passes.Add('all');
    For P := 0 To Passes.Count - 1 Do
    Begin
        If More Then Break;
        Iter := Board.BoardIterator_Create;
        Try
            { One object type per pass; 'all' is the unnarrowed read. A read of }
            { polygons then never walks the tracks: on a 10,000-object board the }
            { pours came last, and a reader that wanted them read everything.    }
            Kind := Trim(Passes[P]);
            If Kind = 'track' Then Iter.AddFilter_ObjectSet(MkSet(eTrackObject))
            Else If Kind = 'arc' Then Iter.AddFilter_ObjectSet(MkSet(eArcObject))
            Else If Kind = 'via' Then Iter.AddFilter_ObjectSet(MkSet(eViaObject))
            Else If Kind = 'region' Then Iter.AddFilter_ObjectSet(MkSet(eRegionObject))
            Else If Kind = 'fill' Then Iter.AddFilter_ObjectSet(MkSet(eFillObject))
            Else If Kind = 'polygon' Then Iter.AddFilter_ObjectSet(MkSet(ePolyObject))
            Else
                Iter.AddFilter_ObjectSet(MkSet(eTrackObject, eArcObject, eViaObject,
                    eRegionObject, eFillObject, ePolyObject));
            { The legacy layer set stops at Mechanical16: the V7 set reaches  }
            { every mechanical layer (issue #149). A layer the legacy set     }
            { cannot hold gets a V7 set of its own, so the board hands out    }
            { that layer only; the match by name below stays as a guard.      }
            Wide := (OnLayer <> eNoLayer) And (GetLayerString(OnLayer) = 'Unknown');
            If (OnLayer <> eNoLayer) And Not Wide Then
                Iter.AddFilter_LayerSet(MkSet(OnLayer))
            Else If Wide Then
            Begin
                OneLayer := LayerSet.CreateLayerSet;
                OneLayer.Include(OnLayer);
                Iter.AddFilter_IPCB_LayerSet(OneLayer);
            End
            Else
                Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
            Iter.AddFilter_Method(eProcessAll);
            Obj := Iter.FirstPCBObject;
            While Obj <> Nil Do
            Begin
                { Selected only: an object not selected is not counted either, }
                { so offset and limit page through the selection itself.       }
                Wanted := True;
                If SelectedOnly Then
                Begin
                    Wanted := False;
                    Try Wanted := Obj.Selected; Except Wanted := False; End;
                End;
                If Wanted And Wide Then
                Begin
                    Try Wanted := LayerDisplayName(Obj.Layer) = LayerDisplayName(OnLayer);
                    Except Wanted := False; End;
                End;
                If Wanted Then
                Begin
                    If Idx >= Offset Then
                    Begin
                        If Emitted >= Limit Then
                        Begin
                            More := True;
                            Break;
                        End;
                        Oid := Obj.ObjectId;
                        If Trace Then LmTrace(IntToStr(Idx) + ' kind=' + IntToStr(Oid) + ' flags');
                        Keepout := False;
                        Try Keepout := Obj.IsKeepout; Except Keepout := False; End;
                        InPoly := False;
                        Try InPoly := Obj.InPolygon; Except InPoly := False; End;
                        { What follows the shape (layer, net, part, pour) is the   }
                        { same for every piece of one pour, and for every object   }
                        { with one layer, net and part: it is built and escaped    }
                        { once and kept under that key. Escaping and joining text  }
                        { is what a read spends its time on, not Altium's calls.   }
                        PourOwner := Nil;
                        NetName := '';
                        OwnerName2 := '';
                        { The pieces of one pour come one after another: the one  }
                        { before's text is used again with no key to build.       }
                        SamePour := False;
                        If InPoly Then
                        Begin
                            Try PourOwner := Obj.Polygon; Except PourOwner := Nil; End;
                            If PourOwner <> Nil Then
                            Begin
                                { The layer too: a plane's outline pieces share one }
                                { owner across the plane layers.                    }
                                PourAddr := PourOwner.I_ObjectAddress;
                                PourLayer := Obj.Layer;
                                SamePour := (Not Keepout) And (LastPourCommon <> '') And (PourAddr = LastPourAddr)
                                    And (PourLayer = LastPourLayer);
                                CKey := 'p' + IntToStr(PourAddr) + '|' + IntToStr(PourLayer);
                            End
                            Else CKey := 'p0|' + IntToStr(Obj.Layer);
                        End
                        Else
                        Begin
                            Try
                                NetObj := Obj.Net;
                                If NetObj <> Nil Then NetName := NetObj.Name;
                            Except
                                NetName := '';
                            End;
                            { Poured copper is never a footprint's own. Read here,  }
                            { not through LmOwner: a script function call costs     }
                            { more than the Altium calls it makes.                  }
                            Try
                                If Obj.InComponent Then OwnerName2 := Obj.Component.Name.Text;
                            Except
                                OwnerName2 := '';
                            End;
                            CKey := IntToStr(Obj.Layer) + '|' + NetName + '|' + OwnerName2;
                        End;
                        If Keepout Then CKey := CKey + '|k';
                        { IndexOf ignores case; the key read back must match exactly. }
                        K := -1;
                        If Not SamePour Then
                        Begin
                            K := CommonKeys.IndexOf(CKey);
                            If K >= 0 Then
                                If CommonKeys[K] <> CKey Then K := -1;
                        End;
                        If SamePour Then
                            Common := LastPourCommon
                        Else If K >= 0 Then
                            Common := Commons[K]
                        Else
                        Begin
                            { Poured copper carries no net of its own: the pour that   }
                            { made it does. Name it here so the reader need not guess  }
                            { the owner from geometry, which fails on nested pours.    }
                            OwnerName := '';
                            OwnerNet := '';
                            If PourOwner <> Nil Then
                            Begin
                                If Trace Then LmTrace(IntToStr(Idx) + ' owner');
                                OwnerName := PourOwner.Name;
                                If PourOwner.Net <> Nil Then OwnerNet := PourOwner.Net.Name;
                            End;
                            If InPoly Then NetName := LmNetName(Obj);
                            If Trace Then LmTrace(IntToStr(Idx) + ' common');
                            Common := ',"layer":"' + LmLayerNameCached(Obj.Layer, LayerKeys, LayerNames)
                                + '","net":"' + EscapeJsonString(NetName)
                                + '","comp":"' + EscapeJsonString(OwnerName2)
                                + '","keepout":' + BoolToJsonStr(Keepout)
                                + ',"in_polygon":' + BoolToJsonStr(InPoly)
                                + ',"pour":"' + EscapeJsonString(OwnerName)
                                + '","pour_net":"' + EscapeJsonString(OwnerNet) + '"}';
                            CommonKeys.Add(CKey);
                            Commons.Add(Common);
                        End;
                        If InPoly And (PourOwner <> Nil) And Not Keepout Then
                        Begin
                            LastPourAddr := PourAddr;
                            LastPourLayer := PourLayer;
                            LastPourCommon := Common;
                        End;
                        Entry := '';
                        { One Format call, not a join per number: each join is a  }
                        { script operation, and tracks are most of a board.        }
                        If Oid = eTrackObject Then
                        Begin
                            Track := Obj;
                            Entry := Format('{"k":"track","v":[%d,%d,%d,%d,%d]%s',
                                [Track.X1, Track.Y1, Track.X2, Track.Y2, Track.Width, Common]);
                        End
                        Else If Oid = eArcObject Then
                        Begin
                            Arc := Obj;
                            Entry := Format('{"k":"arc","v":[%d,%d,%d,%s,%s,%d]%s',
                                [Arc.XCenter, Arc.YCenter, Arc.Radius, FloatToJsonStr(Arc.StartAngle),
                                FloatToJsonStr(Arc.EndAngle), Arc.LineWidth, Common]);
                        End
                        Else If Oid = eViaObject Then
                        Begin
                            Via := Obj;
                            If Trace Then LmTrace(IntToStr(Idx) + ' via sizes');
                            { Size per spanned signal layer. Where Altium removed an  }
                            { unconnected pad the size falls to the hole, and the    }
                            { clearance there is measured from the barrel.            }
                            Sizes := '';
                            For I := 0 To SigLayers.Count - 1 Do
                            Begin
                                Lyr := StrToIntDef(SigLayers[I], 0);
                                If Via.IntersectLayer(Lyr) Then
                                Begin
                                    If Sizes <> '' Then Sizes := Sizes + ',';
                                    Sizes := Sizes + '["' + LmLayerNameCached(Lyr, LayerKeys, LayerNames) + '",'
                                        + IntToStr(Via.SizeOnLayer(Lyr)) + ']';
                                End;
                            End;
                            Entry := '{"k":"via","v":[' + IntToStr(Via.X) + ',' + IntToStr(Via.Y)
                                + ',' + IntToStr(Via.Size) + ',' + IntToStr(Via.HoleSize) + ']'
                                + ',"low":"' + LmLayerNameCached(Via.LowLayer, LayerKeys, LayerNames)
                                + '","high":"' + LmLayerNameCached(Via.HighLayer, LayerKeys, LayerNames)
                                + '","sizes":[' + Sizes + ']' + LmMaskJson(Via) + Common;
                        End
                        Else If Oid = eRegionObject Then
                        Begin
                            Region := Obj;
                            If Trace Then LmTrace(IntToStr(Idx) + ' region shape');
                            Entry := '{"k":"region","kind":' + IntToStr(Region.Kind)
                                + ',"cutout":' + BoolToJsonStr(Region.Kind = eRegionKind_BoardCutout)
                                + ',"copper":' + BoolToJsonStr(Region.Kind = eRegionKind_Copper)
                                + ',' + LmRegionShapeFast(Region) + Common;
                        End
                        Else If Oid = eFillObject Then
                        Begin
                            Fill := Obj;
                            Entry := '{"k":"fill","v":[' + IntToStr(Fill.X1Location) + ','
                                + IntToStr(Fill.Y1Location) + ',' + IntToStr(Fill.X2Location) + ','
                                + IntToStr(Fill.Y2Location) + ',' + FloatToJsonStr(Fill.Rotation) + ']'
                                + Common;
                        End
                        Else If Oid = ePolyObject Then
                        Begin
                            { A pour's BOUNDARY. The copper it pours is its own   }
                            { regions and tracks, which arrive flagged in_polygon.  }
                            Poly := Obj;
                            If Trace Then LmTrace(IntToStr(Idx) + ' polygon points');
                            PolyPts := '';
                            For I := 0 To Poly.PointCount - 1 Do
                            Begin
                                Seg := Poly.Segments[I];
                                If PolyPts <> '' Then PolyPts := PolyPts + ',';
                                If Seg.Kind = ePolySegmentLine Then
                                Begin
                                    PolyPts := PolyPts + '[' + IntToStr(Seg.vx) + ',' + IntToStr(Seg.vy) + ']';
                                End
                                Else
                                Begin
                                    PolyPts := PolyPts + '[' + IntToStr(Seg.vx) + ',' + IntToStr(Seg.vy)
                                        + ',' + IntToStr(Seg.cx) + ',' + IntToStr(Seg.cy) + ','
                                        + IntToStr(Seg.Radius) + ',' + FloatToJsonStr(Seg.Angle1) + ','
                                        + FloatToJsonStr(Seg.Angle2) + ']';
                                End;
                            End;
                            Entry := '{"k":"polygon","name":"' + EscapeJsonString(Poly.Name)
                                + '","pour_over":' + BoolToJsonStr(Poly.PourOver <> ePolygonPourOver_None)
                                + ',"pts":[' + PolyPts + ']' + Common;
                        End;
                        If Entry <> '' Then
                        Begin
                            { Each entry with its comma; a piece drops the first. }
                            Chunk := Chunk + ',' + Entry;
                            Inc(InChunk);
                            If InChunk >= 20 Then
                            Begin
                                Pieces.Add(Copy(Chunk, 2, Length(Chunk)));
                                Chunk := '';
                                InChunk := 0;
                            End;
                        End;
                        Inc(Emitted);
                    End;
                    Inc(Idx);
                End;
                Obj := Iter.NextPCBObject;
            End;
        Finally
            Board.BoardIterator_Destroy(Iter);
        End;
    End;
    { Grouped: the tracks and arcs of dimensions and coordinate markers,    }
    { from those few objects' own pieces. Altium's board text leaves them  }
    { out; read this way, a reader of that text need not walk every track. }
    If WantGrouped And Not More Then
    Begin
        Iter := Board.BoardIterator_Create;
        Try
            Iter.AddFilter_ObjectSet(MkSet(eDimensionObject, eCoordinateObject));
            Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
            Iter.AddFilter_Method(eProcessAll);
            Grp := Iter.FirstPCBObject;
            While Grp <> Nil Do
            Begin
                GIter := Grp.GroupIterator_Create;
                Try
                    GIter.AddFilter_ObjectSet(MkSet(eTrackObject, eArcObject));
                    Obj := GIter.FirstPCBObject;
                    While Obj <> Nil Do
                    Begin
                        Keepout := False;
                        Try Keepout := Obj.IsKeepout; Except Keepout := False; End;
                        Common := ',"layer":"' + LmLayerNameCached(Obj.Layer, LayerKeys, LayerNames)
                            + '","net":"' + EscapeJsonString(LmNetName(Obj))
                            + '","comp":"' + EscapeJsonString(LmOwner(Obj))
                            + '","keepout":' + BoolToJsonStr(Keepout)
                            + ',"in_polygon":false,"pour":"","pour_net":""}';
                        If Obj.ObjectId = eTrackObject Then
                        Begin
                            Track := Obj;
                            Entry := Format('{"k":"track","v":[%d,%d,%d,%d,%d]%s',
                                [Track.X1, Track.Y1, Track.X2, Track.Y2, Track.Width, Common]);
                        End
                        Else
                        Begin
                            Arc := Obj;
                            Entry := Format('{"k":"arc","v":[%d,%d,%d,%s,%s,%d]%s',
                                [Arc.XCenter, Arc.YCenter, Arc.Radius, FloatToJsonStr(Arc.StartAngle),
                                FloatToJsonStr(Arc.EndAngle), Arc.LineWidth, Common]);
                        End;
                        Chunk := Chunk + ',' + Entry;
                        Inc(InChunk);
                        If InChunk >= 20 Then
                        Begin
                            Pieces.Add(Copy(Chunk, 2, Length(Chunk)));
                            Chunk := '';
                            InChunk := 0;
                        End;
                        Inc(Emitted);
                        Obj := GIter.NextPCBObject;
                    End;
                Finally
                    Grp.GroupIterator_Destroy(GIter);
                End;
                Grp := Iter.NextPCBObject;
            End;
        Finally
            Board.BoardIterator_Destroy(Iter);
        End;
    End;
    Passes.Free;
    SigLayers.Free;
    If Chunk <> '' Then Pieces.Add(Copy(Chunk, 2, Length(Chunk)));
    Items := LmJoinPieces(Pieces);
    Pieces.Free;
    LayerKeys.Free;
    LayerNames.Free;
    CommonKeys.Free;
    Commons.Free;
    Body := '"copper":[' + Items + '],"offset":' + IntToStr(Offset)
        + ',"count":' + IntToStr(Emitted) + ',"more":' + BoolToJsonStr(More);
    Result := Body;
End;

Function LmRulesSection(Board : IPCB_Board) : String;
Var
    Iter : IPCB_BoardIterator;
    Rule : IPCB_Rule;
    ClearRule : IPCB_ClearanceConstraint;
    WidthRule : IPCB_MaxMinWidthConstraint;
    HoleRule : IPCB_MaxMinHoleSizeConstraint;
    Room : IPCB_ConfinementConstraint;
    BR : TCoordRect;
    Kind : Integer;
    Items, Typed, Rooms, Body : String;
Begin
    Items := '';
    Iter := Board.BoardIterator_Create;
    Try
        Iter.AddFilter_ObjectSet(MkSet(eRuleObject));
        Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Iter.AddFilter_Method(eProcessAll);
        Rule := Iter.FirstPCBObject;
        While Rule <> Nil Do
        Begin
            Kind := -1;
            Try Kind := Rule.RuleKind; Except Kind := -1; End;
            If Items <> '' Then Items := Items + ',';
            Items := Items + '{"name":"' + EscapeJsonString(Rule.Name)
                + '","kind":' + IntToStr(Kind)
                + ',"enabled":' + BoolToJsonStr(Rule.Enabled)
                + ',"priority":' + IntToStr(Rule.Priority)
                + ',"scope1":"' + EscapeJsonString(Rule.Scope1Expression)
                + '","scope2":"' + EscapeJsonString(Rule.Scope2Expression)
                + '","descriptor":"' + EscapeJsonString(Rule.Descriptor) + '"}';
            Rule := Iter.NextPCBObject;
        End;
    Finally
        Board.BoardIterator_Destroy(Iter);
    End;

    { Typed values, one pass per interface, each local assigned straight }
    { from the iterator: DelphiScript narrows there and nowhere else.    }
    Typed := '';
    Iter := Board.BoardIterator_Create;
    Try
        Iter.AddFilter_ObjectSet(MkSet(eRuleObject));
        Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Iter.AddFilter_Method(eProcessAll);
        ClearRule := Iter.FirstPCBObject;
        While ClearRule <> Nil Do
        Begin
            Kind := -1;
            Try Kind := ClearRule.RuleKind; Except Kind := -1; End;
            If (Kind = eRule_Clearance) Or (Kind = 24) Or (Kind = 52) Or (Kind = 63) Then
            Begin
                If Typed <> '' Then Typed := Typed + ',';
                Typed := Typed + '{"name":"' + EscapeJsonString(ClearRule.Name)
                    + '","gap":' + IntToStr(ClearRule.Gap) + '}';
            End;
            ClearRule := Iter.NextPCBObject;
        End;
    Finally
        Board.BoardIterator_Destroy(Iter);
    End;

    Iter := Board.BoardIterator_Create;
    Try
        Iter.AddFilter_ObjectSet(MkSet(eRuleObject));
        Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Iter.AddFilter_Method(eProcessAll);
        WidthRule := Iter.FirstPCBObject;
        While WidthRule <> Nil Do
        Begin
            If WidthRule.RuleKind = eRule_MaxMinWidth Then
            Begin
                If Typed <> '' Then Typed := Typed + ',';
                Typed := Typed + '{"name":"' + EscapeJsonString(WidthRule.Name)
                    + '","min":' + IntToStr(WidthRule.MinWidth(eTopLayer))
                    + ',"max":' + IntToStr(WidthRule.MaxWidth(eTopLayer))
                    + ',"preferred":' + IntToStr(WidthRule.FavoredWidth(eTopLayer)) + '}';
            End;
            WidthRule := Iter.NextPCBObject;
        End;
    Finally
        Board.BoardIterator_Destroy(Iter);
    End;

    Iter := Board.BoardIterator_Create;
    Try
        Iter.AddFilter_ObjectSet(MkSet(eRuleObject));
        Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Iter.AddFilter_Method(eProcessAll);
        HoleRule := Iter.FirstPCBObject;
        While HoleRule <> Nil Do
        Begin
            If HoleRule.RuleKind = eRule_MaxMinHoleSize Then
            Begin
                If Typed <> '' Then Typed := Typed + ',';
                Typed := Typed + '{"name":"' + EscapeJsonString(HoleRule.Name)
                    + '","hole_min":' + IntToStr(HoleRule.MinLimit)
                    + ',"hole_max":' + IntToStr(HoleRule.MaxLimit) + '}';
            End;
            HoleRule := Iter.NextPCBObject;
        End;
    Finally
        Board.BoardIterator_Destroy(Iter);
    End;

    Rooms := '';
    Iter := Board.BoardIterator_Create;
    Try
        Iter.AddFilter_ObjectSet(MkSet(eRuleObject));
        Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Iter.AddFilter_Method(eProcessAll);
        Room := Iter.FirstPCBObject;
        While Room <> Nil Do
        Begin
            If Room.RuleKind = eRule_ConfinementConstraint Then
            Begin
                BR := Room.BoundingRect;
                If Rooms <> '' Then Rooms := Rooms + ',';
                Rooms := Rooms + '{"name":"' + EscapeJsonString(Room.Name)
                    + '","scope":"' + EscapeJsonString(Room.Scope1Expression)
                    + '","confine_in":' + BoolToJsonStr(Room.Kind = eConfineIn)
                    + ',"bbox":[' + IntToStr(BR.X1) + ',' + IntToStr(BR.Y1) + ','
                    + IntToStr(BR.X2) + ',' + IntToStr(BR.Y2) + ']}';
            End;
            Room := Iter.NextPCBObject;
        End;
    Finally
        Board.BoardIterator_Destroy(Iter);
    End;

    Body := '"rules":[' + Items + '],"typed":[' + Typed + '],"rooms":[' + Rooms + ']';
    Result := Body;
End;

Function LmClassesSection(Board : IPCB_Board) : String;
Var
    Iter, NetIter : IPCB_BoardIterator;
    NetClassObj : IPCB_ObjectClass;
    Net : IPCB_Net;
    Pair : IPCB_DifferentialPair;
    Classes, Members, Pairs, PosName, NegName, Body : String;
Begin
    { Members by IsMember per net: MemberName and MemberCount are not     }
    { exposed on IPCB_ObjectClass to a script and fault as undeclared.   }
    Classes := '';
    Iter := Board.BoardIterator_Create;
    Try
        Iter.AddFilter_ObjectSet(MkSet(eClassObject));
        Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Iter.AddFilter_Method(eProcessAll);
        NetClassObj := Iter.FirstPCBObject;
        While NetClassObj <> Nil Do
        Begin
            If NetClassObj.MemberKind = eClassMemberKind_Net Then
            Begin
                Members := '';
                NetIter := Board.BoardIterator_Create;
                Try
                    NetIter.AddFilter_ObjectSet(MkSet(eNetObject));
                    NetIter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
                    NetIter.AddFilter_Method(eProcessAll);
                    Net := NetIter.FirstPCBObject;
                    While Net <> Nil Do
                    Begin
                        Try
                            If NetClassObj.IsMember(Net) Then
                            Begin
                                If Members <> '' Then Members := Members + ',';
                                Members := Members + '"' + EscapeJsonString(Net.Name) + '"';
                            End;
                        Except End;
                        Net := NetIter.NextPCBObject;
                    End;
                Finally
                    Board.BoardIterator_Destroy(NetIter);
                End;
                If Classes <> '' Then Classes := Classes + ',';
                Classes := Classes + '{"name":"' + EscapeJsonString(NetClassObj.Name)
                    + '","nets":[' + Members + ']}';
            End;
            NetClassObj := Iter.NextPCBObject;
        End;
    Finally
        Board.BoardIterator_Destroy(Iter);
    End;

    Pairs := '';
    Iter := Board.BoardIterator_Create;
    Try
        Iter.AddFilter_ObjectSet(MkSet(eDifferentialPairObject));
        Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Iter.AddFilter_Method(eProcessAll);
        Pair := Iter.FirstPCBObject;
        While Pair <> Nil Do
        Begin
            PosName := '';
            NegName := '';
            Try
                If Pair.PositiveNet <> Nil Then PosName := Pair.PositiveNet.Name;
            Except End;
            Try
                If Pair.NegativeNet <> Nil Then NegName := Pair.NegativeNet.Name;
            Except End;
            If Pairs <> '' Then Pairs := Pairs + ',';
            Pairs := Pairs + '{"name":"' + EscapeJsonString(Pair.Name)
                + '","positive":"' + EscapeJsonString(PosName)
                + '","negative":"' + EscapeJsonString(NegName) + '"}';
            Pair := Iter.NextPCBObject;
        End;
    Finally
        Board.BoardIterator_Destroy(Iter);
    End;

    Body := '"net_classes":[' + Classes + '],"diff_pairs":[' + Pairs + ']';
    Result := Body;
End;

Function LmStampSection(Board : IPCB_Board) : String;
Var
    Counter : IPCB_PrimitiveCounter;
    Iter : IPCB_BoardIterator;
    Comp : IPCB_Component;
    Counts, Parts, Chunk : String;
    Pieces : TStringList;
    N, K, InChunk : Integer;
Begin
    Counts := '';
    Try
        Counter := Board.GetPrimitiveCounter;
        If Counter <> Nil Then
            Counts := IntToStr(Counter.GetObjectCount(eTrackObject)) + ','
                + IntToStr(Counter.GetObjectCount(eArcObject)) + ','
                + IntToStr(Counter.GetObjectCount(eViaObject)) + ','
                + IntToStr(Counter.GetObjectCount(ePadObject)) + ','
                + IntToStr(Counter.GetObjectCount(eRegionObject)) + ','
                + IntToStr(Counter.GetObjectCount(eFillObject)) + ','
                + IntToStr(Counter.GetObjectCount(ePolyObject)) + ','
                + IntToStr(Counter.GetObjectCount(eComponentObject)) + ','
                + IntToStr(Counter.GetObjectCount(eTextObject));
    Except
        Counts := '';
    End;
    Pieces := TStringList.Create;
    Chunk := '';
    InChunk := 0;
    N := 0;
    Iter := Board.BoardIterator_Create;
    Try
        Iter.AddFilter_ObjectSet(MkSet(eComponentObject));
        Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Iter.AddFilter_Method(eProcessAll);
        Comp := Iter.FirstPCBObject;
        While Comp <> Nil Do
        Begin
            If Chunk <> '' Then Chunk := Chunk + ',';
            Chunk := Chunk + '[' + IntToStr(Comp.X) + ',' + IntToStr(Comp.Y) + ','
                + FloatToJsonStr(Comp.Rotation) + ',' + IntToStr(Comp.Layer) + ']';
            Inc(N);
            Inc(InChunk);
            If InChunk >= 200 Then
            Begin
                Pieces.Add(Chunk);
                Chunk := '';
                InChunk := 0;
            End;
            Comp := Iter.NextPCBObject;
        End;
    Finally
        Board.BoardIterator_Destroy(Iter);
    End;
    If Chunk <> '' Then Pieces.Add(Chunk);
    Parts := '';
    For K := 0 To Pieces.Count - 1 Do
    Begin
        If K > 0 Then Parts := Parts + ',';
        Parts := Parts + Pieces[K];
    End;
    Pieces.Free;
    Result := '"file":"' + EscapeJsonString(Board.FileName) + '","loop":'
        + IntToStr(LoopStartTick) + ',"serial":' + IntToStr(CommandSerial)
        + ',"counts":[' + Counts + '],"parts":[' + Parts + ']';
End;

Function PCB_GetLayoutModel(Params : String; RequestId : String) : String;
Var
    Board : IPCB_Board;
    Section, Body, Response : String;
    Offset, Limit : Integer;
    Kinds, KindList, KindOne, LayerStr, Bad : String;
    OnLayer : TLayer;
Begin
    Board := GetPCBBoardAnywhere(0);
    If Board = Nil Then
    Begin
        Response := BuildErrorResponse(RequestId, 'NO_PCB', 'No PCB document is active');
        Result := Response;
        Exit;
    End;

    Section := LowerCase(ExtractJsonValue(Params, 'section'));
    Offset := StrToIntDef(ExtractJsonValue(Params, 'offset'), 0);
    Limit := StrToIntDef(ExtractJsonValue(Params, 'limit'), 1500);
    If Limit <= 0 Then Limit := 1500;

    Body := '';
    If Section = 'board' Then Body := LmBoardSection(Board);
    If Section = 'stamp' Then Body := LmStampSection(Board);
    If Section = 'components' Then Body := LmComponentsSection(Board);
    If Section = 'pads' Then Body := LmPadsSection(Board, Offset, Limit);
    If Section = 'copper' Then
    Begin
        { kinds, layer and selected narrow the copper read. A kind or layer }
        { not known is refused, not dropped: a typo must not read as "none".}
        Kinds := LowerCase(Trim(ExtractJsonValue(Params, 'kinds')));
        KindList := '';
        Bad := '';
        While Kinds <> '' Do
        Begin
            KindOne := LmNextKind(Kinds);
            If KindOne = '' Then Continue;
            If LmCopperKindKnown(KindOne) Then
            Begin
                If KindList <> '' Then KindList := KindList + ',';
                KindList := KindList + KindOne;
            End
            Else
                Bad := Bad + ' ' + KindOne;
        End;
        If Bad <> '' Then
        Begin
            Result := BuildErrorResponse(RequestId, 'BAD_KINDS',
                'kinds takes track, arc, via, region, fill, polygon; got' + Bad);
            Exit;
        End;
        OnLayer := eNoLayer;
        LayerStr := Trim(ExtractJsonValue(Params, 'layer'));
        If LayerStr <> '' Then
        Begin
            OnLayer := ResolveLayerId(Board, LayerStr);
            If OnLayer = eNoLayer Then
            Begin
                Result := BuildErrorResponse(RequestId, 'UNKNOWN_LAYER',
                    'Unknown layer name: ' + LayerStr + '. ' + BoardLayerNamesHint(Board));
                Exit;
            End;
        End;
        Body := LmCopperSection(Board, Offset, Limit,
            LowerCase(ExtractJsonValue(Params, 'trace')) = 'true', KindList, OnLayer,
            LowerCase(ExtractJsonValue(Params, 'selected')) = 'true');
    End;
    If Section = 'rules' Then Body := LmRulesSection(Board);
    If Section = 'classes' Then Body := LmClassesSection(Board);

    If Body = '' Then
    Begin
        Response := BuildErrorResponse(RequestId, 'BAD_SECTION',
            'section must be one of board, stamp, text, components, pads, '
            + 'copper, rules, classes; got "' + Section + '"');
        Result := Response;
        Exit;
    End;

    Response := BuildSuccessResponse(RequestId,
        '{"section":"' + Section + '","units":"coord","coord_per_mil":10000,' + Body + '}');
    Result := Response;
End;

Function SaveBoardFileAs(Path, BackupPath : String) : Boolean;
Var
    Doc : IServerDocument;
    AgeBefore : Integer;
Begin
    Result := False;
    If SaveHeldBack(BackupPath) Then Exit;
    AgeBefore := -1;
    If FileExists(BackupPath) Then
    Begin
        Try AgeBefore := FileAge(BackupPath); Except AgeBefore := -1; End;
    End;
    Doc := Nil;
    Try Doc := Client.OpenDocument('PCB', Path); Except Doc := Nil; End;
    If Doc = Nil Then Exit;
    Try
        Doc.SetFileName(BackupPath);
        Doc.SetModified(True);
        Doc.DoFileSave('');
    Finally
        Try Doc.SetFileName(Path); Except NoteWriteFailed('point the old target back at its own file'); End;
        Try Doc.SetModified(False); Except { closed on the next line, and nothing saves it } End;
        Try Client.CloseDocument(Doc); Except End;
    End;
    If FileExists(BackupPath) Then
    Begin
        Try Result := FileAge(BackupPath) <> AgeBefore; Except Result := False; End;
    End;
End;

Function PCB_SaveCopyAs(Params : String; RequestId : String) : String;
Var
    Board : IPCB_Board;
    ServerDoc, TargetDoc : IServerDocument;
    TargetPath, SourcePath, AfterPath, BackupPath, Response, Why : String;
    WasModified, TargetExisted, Written, BackedUp : Boolean;
    AgeBefore, AgeAfter : Integer;
Begin
    TargetPath := ExtractJsonValue(Params, 'target_path');
    If TargetPath = '' Then
    Begin
        Response := BuildErrorResponse(RequestId, 'MISSING_PARAM', 'target_path is required');
        Result := Response;
        Exit;
    End;
    Board := GeoMapBoard(Params, Why);
    If Board = Nil Then
    Begin
        Response := BuildErrorResponse(RequestId, 'NO_PCB', Why);
        Result := Response;
        Exit;
    End;
    SourcePath := Board.FileName;
    If UpperCase(SourcePath) = UpperCase(TargetPath) Then
    Begin
        Response := BuildErrorResponse(RequestId, 'SAME_PATH',
            'target_path is the open board itself; use app_save_document to save it');
        Result := Response;
        Exit;
    End;
    TargetDoc := Nil;
    Try TargetDoc := Client.GetDocumentByPath(TargetPath); Except TargetDoc := Nil; End;
    If TargetDoc <> Nil Then
    Begin
        Response := BuildErrorResponse(RequestId, 'TARGET_OPEN',
            TargetPath + ' is open in Altium. Close it first: writing under an '
            + 'open document is how its edits get lost.');
        Result := Response;
        Exit;
    End;
    TargetExisted := FileExists(TargetPath);
    If LowerCase(ExtractJsonValue(Params, 'check_only')) = 'true' Then
    Begin
        Response := BuildSuccessResponse(RequestId,
            '{"source":"' + EscapeJsonString(SourcePath) + '"'
            + ',"target":"' + EscapeJsonString(TargetPath) + '"'
            + ',"target_exists":' + BoolToJsonStr(TargetExisted)
            + ',"written":false}');
        Result := Response;
        Exit;
    End;
    ServerDoc := Nil;
    Try ServerDoc := Client.GetDocumentByPath(SourcePath); Except ServerDoc := Nil; End;
    If ServerDoc = Nil Then
    Begin
        Response := BuildErrorResponse(RequestId, 'NOT_OPEN',
            'The board ' + SourcePath + ' has no open document to save from');
        Result := Response;
        Exit;
    End;

    BackupPath := ExtractJsonValue(Params, 'backup_path');
    BackedUp := False;
    If TargetExisted And (BackupPath <> '') Then
    Begin
        BackedUp := SaveBoardFileAs(TargetPath, BackupPath);
        If Not BackedUp Then
        Begin
            Response := BuildErrorResponse(RequestId, 'BACKUP_FAILED',
                'Altium did not write the backup of ' + TargetPath + ' at '
                + BackupPath + '. Nothing was written; pass backup=False to '
                + 'overwrite without one.');
            Result := Response;
            Exit;
        End;
    End;

    WasModified := False;
    Try WasModified := ServerDoc.Modified; Except End;
    AgeBefore := -1;
    If TargetExisted Then
    Begin
        Try AgeBefore := FileAge(TargetPath); Except AgeBefore := -1; End;
    End;
    { The rename lasts for the one save. Put back in Finally, so a failed  }
    { save cannot leave the open board pointing at the copy.               }
    Try
        ServerDoc.SetFileName(TargetPath);
        ServerDoc.SetModified(True);
        ServerDoc.DoFileSave('');
    Finally
        { Left undone, the open board would save over the copy. }
        Try ServerDoc.SetFileName(SourcePath); Except NoteWriteFailed('point the board back at its own file'); End;
        Try ServerDoc.SetModified(WasModified); Except NoteWriteFailed('restore the board modified flag'); End;
    End;
    AgeAfter := -1;
    If FileExists(TargetPath) Then
    Begin
        Try AgeAfter := FileAge(TargetPath); Except AgeAfter := -1; End;
    End;
    Written := (AgeAfter >= 0) And (AgeAfter <> AgeBefore);
    AfterPath := '';
    Try AfterPath := Board.FileName; Except End;
    If Not BackedUp Then BackupPath := '';

    Response := BuildSuccessResponse(RequestId,
        '{"source":"' + EscapeJsonString(SourcePath) + '"'
        + ',"target":"' + EscapeJsonString(TargetPath) + '"'
        + ',"target_existed":' + BoolToJsonStr(TargetExisted)
        + ',"written":' + BoolToJsonStr(Written)
        + ',"backup":"' + EscapeJsonString(BackupPath) + '"'
        + ',"open_board_path":"' + EscapeJsonString(AfterPath) + '"}');
    Result := Response;
End;
