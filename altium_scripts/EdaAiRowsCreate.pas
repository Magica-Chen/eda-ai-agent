{ SPDX-License-Identifier: Apache-2.0 }
{ Copyright (c) 2026 George Saliba <george.saliba@salitronic.com>       }
{ Copyright (c) 2026 Vincent Himpe <vincent.himpe@gmail.com>            }
{ Modified by eda-ai-agent contributors for the Altium-only bridge. }

Function RowsPcbCreateSpec(Kind : String) : String;
Begin
    Result := StringReplace(RowsPcbSpec(Kind), '|net:s:r', '|net:s:w', -1);
End;

Function RowsPcbCreate(Kind : String; Params : String; RequestId : String) : String;
Var
    Spec, Problem, Code, Path, Notes, Key, V, LayerCache, IdsJ, Addr : String;
    Board : IPCB_Board;
    Obj : IPCB_Primitive;
    Iterator : IPCB_BoardIterator;
    Net : IPCB_Net;
    Nets : TInterfaceList;
    NetNames, Ids, Texts, RS, RE, Keys, Vals, Types : TStringList;
    K, S, E, F, NRows, Created, Failed, ObjType, NetAt : Integer;
    WriteLayer : TLayer;
    Ok, HasLayer, WantNets : Boolean;
Begin
    ObjType := RowsPcbObjType(Kind);
    Spec := RowsPcbCreateSpec(Kind);
    Ids := TStringList.Create;
    Texts := TStringList.Create;
    RS := TStringList.Create;
    RE := TStringList.Create;
    Keys := TStringList.Create;
    Vals := TStringList.Create;
    Types := TStringList.Create;
    NetNames := TStringList.Create;
    Nets := TInterfaceList.Create;
    Try
        Problem := RowsTakeRows(Spec, Params, '',
            Ids, Texts, RS, RE, Keys, Vals, Types, Code);
        If Problem <> '' Then
        Begin
            Result := BuildErrorResponse(RequestId, Code, Problem);
            Exit;
        End;
        NRows := Ids.Count;
        Board := RowsFocusedBoard(Path, Problem);
        If Board = Nil Then
        Begin
            Result := BuildErrorResponse(RequestId, 'NO_PCB', Problem);
            Exit;
        End;
        WantNets := Keys.IndexOf('net') >= 0;
        If WantNets Then
        Begin
            Iterator := Board.BoardIterator_Create;
            Try
                Iterator.AddFilter_ObjectSet(MkSet(eNetObject));
                Iterator.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
                Iterator.AddFilter_Method(eProcessAll);
                Net := Iterator.FirstPCBObject;
                While Net <> Nil Do
                Begin
                    V := '';
                    Try V := Net.Name; Except End;
                    NetNames.Add(UpperCase(V));
                    Nets.Add(Net);
                    Net := Iterator.NextPCBObject;
                End;
            Finally
                Board.BoardIterator_Destroy(Iterator);
            End;
        End;

        { every layer and net, before the first object }
        Notes := '';
        LayerCache := '';
        For K := 0 To NRows - 1 Do
        Begin
            S := StrToInt(RS.Strings[K]);
            E := StrToInt(RE.Strings[K]);
            HasLayer := False;
            For F := S To E - 1 Do
            Begin
                Key := Keys.Strings[F];
                V := Vals.Strings[F];
                If Key = 'layer' Then
                Begin
                    HasLayer := True;
                    If ResolveLayerIdCached(Board, V, LayerCache) = eNoLayer Then
                        Notes := Notes + 'row ' + Ids.Strings[K] + ': no layer named "' + V + '";';
                End
                Else If (Key = 'net') And (Trim(V) <> '') Then
                    If NetNames.IndexOf(UpperCase(Trim(V))) < 0 Then
                        Notes := Notes + 'row ' + Ids.Strings[K] + ': no net named "' + V + '";';
            End;
            If Not HasLayer Then
                Notes := Notes + 'row ' + Ids.Strings[K] + ': a new ' + Kind + ' needs layer=;';
            If Kind = 'region' Then
            Begin
                V := RowsFlatValue(Keys, Vals, S, E, 'outline');
                If V = '' Then
                    Notes := Notes + 'row ' + Ids.Strings[K] + ': a new region needs outline=;'
                Else If Not RowsOutlineOk(V) Then
                    Notes := Notes + 'row ' + Ids.Strings[K] + ': outline is not three or more vertices x,y or x,y,sweep;';
            End;
        End;
        If Notes <> '' Then
        Begin
            Result := BuildErrorResponse(RequestId, 'ROWS_REFUSED',
                Notes + ' nothing was created');
            Exit;
        End;
        RowsProfMark('find');

        Created := 0;
        Failed := 0;
        IdsJ := '';
        PcbBeginEdit(0);
        Try
            For K := 0 To NRows - 1 Do
            Begin
                S := StrToInt(RS.Strings[K]);
                E := StrToInt(RE.Strings[K]);
                Ok := True;
                Addr := '-';
                Try
                    Obj := PCBServer.PCBObjectFactory(ObjType, eNoDimension, eCreate_Default);
                    For F := S To E - 1 Do
                        If RowsFlatWrites(Keys, F) Then
                        Begin
                            Key := Keys.Strings[F];
                            V := Vals.Strings[F];
                            If Key = 'net' Then
                            Begin
                                If Trim(V) <> '' Then
                                Begin
                                    NetAt := NetNames.IndexOf(UpperCase(Trim(V)));
                                    Net := Nets.Items[NetAt];
                                    Obj.Net := Net;
                                End;
                            End
                            Else
                            Begin
                                WriteLayer := eNoLayer;
                                If Key = 'layer' Then
                                    WriteLayer := ResolveLayerIdCached(Board, V, LayerCache);
                                If Not RowsPcbSet(Obj, Kind, Key, V, 'coord', WriteLayer) Then
                                Begin
                                    Ok := False;
                                    Notes := Notes + 'row ' + Ids.Strings[K] + ': ' + Key
                                        + ' was not written;';
                                End;
                            End;
                        End;
                    Board.AddPCBObject(Obj);
                    PCBServer.SendMessageToRobots(Board.I_ObjectAddress, c_Broadcast,
                        PCBM_BoardRegisteration, Obj.I_ObjectAddress);
                    Addr := IntToStr(Obj.I_ObjectAddress);
                Except
                    Ok := False;
                    Notes := Notes + 'row ' + Ids.Strings[K] + ': raised;';
                End;
                If Ok Then Inc(Created) Else Inc(Failed);
                IdsJ := IdsJ + ',"' + Addr + '"';
            End;
        Finally
            PcbEndEdit(0);
        End;
        RowsProfMark('create');
        Try Board.ViewManager_FullUpdate; Except End;
        MarkDocDirtyByPath(Board.FileName);
        RowsProfMark('settle');

        Result := BuildSuccessResponse(RequestId,
            '{"doc":"pcb","kind":"' + Kind + '"'
            + ',"rows":' + IntToStr(NRows)
            + ',"created":' + IntToStr(Created)
            + ',"failed":' + IntToStr(Failed)
            + ',"results":[]'
            + ',"ids":[' + Copy(IdsJ, 2, Length(IdsJ)) + ']'
            + ',"note":"' + EscapeJsonString(Notes) + '"'
            + RowsProfJson(0) + '}');
    Finally
        Ids.Free;  Texts.Free;  NetNames.Free;
        RS.Free;  RE.Free;  Keys.Free;  Vals.Free;  Types.Free;
    End;
End;

Function RowsPcbDelete(Kind : String; Params : String; RequestId : String) : String;
Var
    Spec, Problem, Code, Path, Route, NetWant, OwnerWant, PouredWant, PatWant, Everything : String;
    Board : IPCB_Board;
    Obj : IPCB_Primitive;
    Conds, CF, CO, CV, CT, Desigs, Fields, Types, Lines, Ids, Hits, FoundK : TStringList;
    Found, Again : TInterfaceList;
    LayerId : TLayer;
    HasLayer, HasBounds, More : Boolean;
    BL, BB, BR, BT, Matched, Scanned, Repeats, Before, Remain, J : Integer;
Begin
    Spec := RowsPcbSpec(Kind);
    Everything := LowerCase(Trim(ExtractJsonValue(Params, 'all')));
    Conds := Nil;
    CF := Nil;  CO := Nil;  CV := Nil;  CT := Nil;
    Desigs := TStringList.Create;
    Desigs.Sorted := True;
    Fields := TStringList.Create;
    Types := TStringList.Create;
    Lines := TStringList.Create;
    Ids := TStringList.Create;
    Hits := TStringList.Create;
    FoundK := TStringList.Create;
    Found := TInterfaceList.Create;
    Again := TInterfaceList.Create;
    Try
        Conds := RowsCompileWhere(Spec, ExtractJsonValue(Params, 'where'), Problem);
        If Problem <> '' Then
        Begin
            Result := BuildErrorResponse(RequestId, 'BAD_WHERE',
                Problem + '; nothing was removed');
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
        Problem := RowsPcbScope(Params, Board, 'coord', NetWant, OwnerWant, PouredWant, PatWant,
            Desigs, HasLayer, LayerId, HasBounds, BL, BB, BR, BT, Code);
        If Problem <> '' Then
        Begin
            Result := BuildErrorResponse(RequestId, Code, Problem + '; nothing was removed');
            Exit;
        End;
        { free objects only: a part's and a pour's are theirs }
        OwnerWant := 'free';
        PouredWant := 'exclude';
        PatWant := '';
        Desigs.Text := '';
        If (Conds.Count = 0) And (NetWant = '') And (Not HasLayer) And (Not HasBounds)
            And (Everything <> 'true') Then
        Begin
            Result := BuildErrorResponse(RequestId, 'MISSING_PARAMS',
                'give where=, or a net / layer / bounds scope, or all=true for every free '
                + Kind + ' of the board; nothing was removed');
            Exit;
        End;
        RowsProfMark('open');
        Matched := 0;  Scanned := 0;  Repeats := 0;  More := False;
        Route := RowsPcbWalk(Board, Fields, Kind, 'collect', 'coord', NetWant, HasLayer, LayerId,
            OwnerWant, PouredWant, Desigs, PatWant, HasBounds, BL, BB, BR, BT, Fields, Types,
            CF, CO, CV, CT, Lines, 0, 0, Matched, More, Ids, Hits, Found, FoundK,
            Repeats, Scanned);
        Before := Found.Count;
        RowsProfMark('find');
        Remain := Before;
        If Before > 0 Then
        Begin
            PcbBeginEdit(0);
            Try
                For J := 0 To Found.Count - 1 Do
                Begin
                    Obj := Found.Items[J];
                    Try
                        PCBServer.SendMessageToRobots(Board.I_ObjectAddress, c_Broadcast,
                            PCBM_BoardRegisteration, Obj.I_ObjectAddress);
                        Board.RemovePCBObject(Obj);
                    Except
                        { not lost: the fresh walk after the edit counts what stayed }
                    End;
                End;
            Finally
                PcbEndEdit(0);
            End;
            Matched := 0;  Scanned := 0;  Repeats := 0;  More := False;
            RowsPcbWalk(Board, Fields, Kind, 'collect', 'coord', NetWant, HasLayer, LayerId,
                OwnerWant, PouredWant, Desigs, PatWant, HasBounds, BL, BB, BR, BT, Fields, Types,
                CF, CO, CV, CT, Lines, 0, 0, Matched, More, Ids, Hits, Again, FoundK,
                Repeats, Scanned);
            Remain := Again.Count;
            Try Board.ViewManager_FullUpdate; Except End;
            MarkDocDirtyByPath(Board.FileName);
        End;
        RowsProfMark('remove');
        Result := BuildSuccessResponse(RequestId,
            '{"doc":"pcb","kind":"' + Kind + '"'
            + ',"matched":' + IntToStr(Before)
            + ',"removed":' + IntToStr(Before - Remain)
            + ',"left":' + IntToStr(Remain)
            + ',"route":"' + Route + '"'
            + RowsProfJson(0) + '}');
    Finally
        If Conds <> Nil Then Conds.Free;
        If CF <> Nil Then CF.Free;
        If CO <> Nil Then CO.Free;
        If CV <> Nil Then CV.Free;
        If CT <> Nil Then CT.Free;
        Desigs.Free;  Fields.Free;  Types.Free;  Lines.Free;
        Ids.Free;  Hits.Free;  FoundK.Free;
    End;
End;
