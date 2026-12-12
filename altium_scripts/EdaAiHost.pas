{ SPDX-License-Identifier: Apache-2.0 }
{ Copyright (c) 2026 George Saliba <george.saliba@salitronic.com>                                      }
{ Modified by eda-ai-agent contributors for the Altium-only bridge. }

Function SavingRefusal(Command : String; Params : String; RequestId : String) : String;
Var
    Named : String;
Begin
    Result := '';
    If Not SavingOff Then Exit;
    If (Command = 'application.save_all') Or (Command = 'project.save_all')
        Or (Command = 'application.save_document') Or (Command = 'project.save') Then
    Begin
        Result := SavingOffError(RequestId, 'This command saves documents.');
        Exit;
    End;
    If (Command = 'application.create_document') Or (Command = 'generic.add_sheet') Then
    Begin
        Result := SavingOffError(RequestId, 'A new document is created by writing its file.');
        Exit;
    End;
    If Command = 'project.rename_document' Then
    Begin
        Result := SavingOffError(RequestId, 'A rename is made by saving the document under its new name.');
        Exit;
    End;
    If (Command = 'pcb.make_library') Or (Command = 'pcb.make_pad_via_library') Then
    Begin
        Result := SavingOffError(RequestId, 'The library is made by writing a new file.');
        Exit;
    End;
    If (Command = 'pcb.save_copy_as')
        And (LowerCase(ExtractJsonValue(Params, 'check_only')) <> 'true') Then
    Begin
        Result := SavingOffError(RequestId, 'A copy is made by saving the board to a new file.');
        Exit;
    End;
    If (Command = 'generic.simcfg_document')
        And (LowerCase(ExtractJsonValue(Params, 'action')) = 'save') Then
    Begin
        Result := SavingOffError(RequestId, 'This saves the simulation settings file.');
        Exit;
    End;
    If (Command = 'project.close') And (ExtractJsonValue(Params, 'save') <> 'false') Then
    Begin
        Result := SavingOffError(RequestId, 'Closing with save writes the project first; '
            + 'pass save=false to close without saving. Nothing was closed.');
        Exit;
    End;
    If Command = 'application.execute_menu' Then
    Begin
        If Pos('SAVE', UpperCase(ExtractJsonValue(Params, 'menu_path'))) > 0 Then
            Result := SavingOffError(RequestId, 'This menu item saves.');
        Exit;
    End;
    If (Command = 'application.run_process') Or (Command = 'generic.run_process') Then
    Begin
        Named := ExtractJsonValue(Params, 'process_name') + ExtractJsonValue(Params, 'process');
        If Pos('SAVE', UpperCase(Named)) > 0 Then
            Result := SavingOffError(RequestId, 'The process ' + Named + ' saves.');
    End;
End;

Procedure ResetItemState(Dummy : Integer);
Begin
    SheetsSeen := 0;
    SheetsSkipped := 0;
    WritesFailed := 0;
    WritesFailedAt := '';
    LibScopeName := '';
    LibScopePart := 0;
    BoardFallbackPath := '';
    BoardFallbackFrom := '';
    BoardMissWhy := '';
    SavesHeld := 0;
    HeldFiles := '';
End;

Procedure ResetRequestState(Dummy : Integer);
Begin
    PcbEditDepth := 0;
    SchEditOpen := '|';
    SchBulkHold := False;
    { the rows stage profile (RowsProfStart turns it on per request) }
    RowsProfOn := False;
    RowsProfText := '';
    RowsProfTick := 0;
    RowsProfStartTick := 0;
    ResetPropertyDiag(0);
    ResetItemState(0);
End;

Function ActionHasPrefix(Verb : String; Prefix : String) : Boolean;
Begin
    Result := Copy(Verb, 1, Length(Prefix)) = Prefix;
End;

Function CommandVerb(Command : String) : String;
Var
    Verb : String;
Begin
    Verb := LowerCase(Trim(Command));
    If Pos('.', Verb) > 0 Then Verb := Copy(Verb, Pos('.', Verb) + 1, Length(Verb));
    Result := Verb;
End;

Function CommandIsReadOnly(Command : String) : Boolean;
Var
    Verb : String;
Begin
    Verb := CommandVerb(Command);
    Result := ActionHasPrefix(Verb, 'get_')
        Or ActionHasPrefix(Verb, 'list_')
        Or ActionHasPrefix(Verb, 'query')
        Or ActionHasPrefix(Verb, 'read_')
        Or ActionHasPrefix(Verb, 'find_')
        Or ActionHasPrefix(Verb, 'count')
        Or ActionHasPrefix(Verb, 'audit_')
        Or ActionHasPrefix(Verb, 'check_')
        Or ActionHasPrefix(Verb, 'calc_')
        Or ActionHasPrefix(Verb, 'export_')
        Or ActionHasPrefix(Verb, 'render_')
        Or ActionHasPrefix(Verb, 'probe_')
        Or ActionHasPrefix(Verb, 'inspect_')
        Or ActionHasPrefix(Verb, 'diff_')
        Or ActionHasPrefix(Verb, 'compare_')
        Or (Verb = 'ping')
        Or (Verb = 'layer_info')
        Or (Verb = 'pick')
        Or (Verb = 'format_value');
End;

Function CommandOnlyLooks(Command : String) : Boolean;
Var
    Verb : String;
Begin
    Verb := CommandVerb(Command);
    Result := CommandIsReadOnly(Command)
        Or (Verb = 'focus_board')
        Or (Verb = 'set_active_document')
        Or (Verb = 'cockpit_state')
        Or (Verb = 'zoom')
        Or (Verb = 'switch_view')
        Or (Verb = 'refresh_document')
        Or (Verb = 'highlight_net')
        Or (Verb = 'clear_highlights')
        Or (Verb = 'layer_view')
        Or (Verb = 'document_owners')
        Or (Verb = 'claim_document')
        Or (Verb = 'release_document')
        Or (Verb = 'open')
        Or (Verb = 'acknowledge_lost')
        Or (Verb = 'set_active_project');
End;

Function CommandLeavesDocuments(Command : String; Params : String) : Boolean;
Var
    Verb, Op, Proc : String;
Begin
    Verb := CommandVerb(Command);
    Op := LowerCase(Trim(ExtractJsonValue(Params, 'action')));
    Proc := '';
    If Verb = 'run_process' Then
    Begin
        Proc := LowerCase(Trim(ExtractJsonValue(Params, 'process')));
        If Proc = '' Then Proc := LowerCase(Trim(ExtractJsonValue(Params, 'process_name')));
        If Pos(':', Proc) > 0 Then Proc := Copy(Proc, Pos(':', Proc) + 1, Length(Proc));
        If Proc = '' Then Proc := '?';
    End;
    Result := CommandOnlyLooks(Command)
        Or ActionHasPrefix(Verb, 'save')
        Or ActionHasPrefix(Verb, 'close')
        Or ActionHasPrefix(Verb, 'select')
        Or ActionHasPrefix(Verb, 'deselect')
        Or ActionHasPrefix(Verb, 'install_')
        Or ActionHasPrefix(Verb, 'uninstall_')
        Or ActionHasPrefix(Verb, 'reload_')
        Or ActionHasPrefix(Verb, 'measure_')
        Or ActionHasPrefix(Verb, 'zoom')
        Or ActionHasPrefix(Verb, 'run_outjob')
        Or (Verb = 'autosave')
        Or (Verb = 'stop_server')
        Or (Verb = 'exit_active_command')
        Or (Verb = 'compile')
        Or (Verb = 'force_recompile')
        Or (Verb = 'cross_probe')
        Or (Verb = 'run_erc')
        Or (Verb = 'run_drc')
        Or (Verb = 'generate_output')
        Or (Verb = 'footprint_export')
        Or (Verb = 'extract_intlib')
        Or (Verb = 'search')
        Or (Verb = 'library_lookup')
        Or (Verb = 'dashboard_snapshot')
        Or (Verb = 'output_panel')
        Or (Verb = 'explain_pin')
        Or (Verb = 'crossref_net')
        Or (Verb = 'run_simulation')
        Or (Verb = 'run_spice_deck')
        Or (Verb = 'diag_workspace')
        Or (Verb = 'set_current_component')
        Or (Verb = 'set_current_footprint')
        Or (Verb = 'rewrite_file')
        Or (Verb = 'load_project_sheets')
        Or (Verb = 'add_document')
        Or (Verb = 'remove_document')
        Or (Verb = 'create_document')
        Or (Verb = 'rename_document')
        Or (Verb = 'file_info')
        Or (Verb = 'pour_outline')
        Or (Verb = 'pours_at')
        Or (Verb = 'pour_copper')
        Or (Verb = 'object_outline')
        Or (Verb = 'part_outlines')
        Or (Verb = 'net_figures')
        Or (Verb = 'connected_copper')
        Or (Verb = 'special_strings')
        Or (Verb = 'rule_scope_check')
        Or (Verb = 'copper_layers')
        Or (Verb = 'dump_free_primitives')
        Or (Verb = 'editor_options')
        Or (Verb = 'sch_editor_options')
        Or (Verb = 'polygon_repour_mode')
        Or (Verb = 'view')
        Or (Op = 'get')
        Or (Op = 'list')
        Or (Op = 'read')
        Or (Op = 'status')
        Or ActionHasPrefix(Proc, 'openobject')
        Or ActionHasPrefix(Proc, 'saveobject')
        Or ActionHasPrefix(Proc, 'closeobject')
        Or ActionHasPrefix(Proc, 'saveall')
        Or ActionHasPrefix(Proc, 'zoom')
        Or ActionHasPrefix(Proc, 'jump')
        Or ActionHasPrefix(Proc, 'select')
        Or ActionHasPrefix(Proc, 'deselect')
        Or ActionHasPrefix(Proc, 'gotolibrarycomponent')
        Or ActionHasPrefix(Proc, 'firstcomponent')
        Or ActionHasPrefix(Proc, 'nextcomponent')
        Or ActionHasPrefix(Proc, 'lastcomponent')
        Or ActionHasPrefix(Proc, 'previouscomponent')
        Or ActionHasPrefix(Proc, 'setcurrentlayer')
        Or ActionHasPrefix(Proc, 'managelayersets')
        Or ActionHasPrefix(Proc, 'changeviewconfiguration')
        Or ActionHasPrefix(Proc, 'togglecomponentdisplaymode');
End;

Function CommandTarget(Params : String; Focus : String) : String;
Var
    Scope : String;
Begin
    { The document Ensure put in front (#428) is the narrowest name of all. }
    Result := ExtractJsonValue(Params, 'target_document');
    If Result = '' Then Result := ExtractJsonValue(Params, 'board_path');
    If Result = '' Then Result := ExtractJsonValue(Params, 'expect_file');
    If Result = '' Then Result := ExtractJsonValue(Params, 'file_path');
    If Result = '' Then Result := ExtractJsonValue(Params, 'library_path');
    If Result = '' Then Result := ExtractJsonValue(Params, 'sheet_path');
    If Result = '' Then Result := ExtractJsonValue(Params, 'document_path');
    If Result = '' Then Result := ExtractJsonValue(Params, 'outjob_path');
    If Result = '' Then
    Begin
        Scope := ExtractJsonValue(Params, 'scope');
        If LowerCase(Copy(Scope, 1, 4)) = 'doc:' Then
            Result := Copy(Scope, 5, Length(Scope));
    End;
    If Result = '' Then Result := ExtractJsonValue(Params, 'project_path');
    If Result = '' Then Result := Focus;
End;

Function EdFrontPath(Dummy : Integer) : String;
Var
    View : IServerDocumentView;
    Doc : IServerDocument;
Begin
    Result := '';
    Try
        View := Client.CurrentView;
        If View <> Nil Then
        Begin
            Doc := View.OwnerDocument;
            If Doc <> Nil Then Result := Doc.FileName;
        End;
    Except
        Result := '';
    End;
    If Not EdLooksFull(Result) Then Result := EdOpenFullPath(CurrentFocusedDocPath(0));
End;

Function EdProjectsOf(Path : String) : String;
Var
    Workspace : IWorkspace;
    Proj : IProject;
    Doc : IDocument;
    I, J : Integer;
    Want, Have, ProjPath : String;
    Held : Boolean;
Begin
    Result := '';
    Want := EdKey(Path);
    If Want = '' Then Exit;
    Workspace := Nil;
    Try Workspace := GetWorkspace; Except Workspace := Nil; End;
    If Workspace = Nil Then Exit;
    For I := 0 To Workspace.DM_ProjectCount - 1 Do
    Begin
        Proj := Nil;
        Try Proj := Workspace.DM_Projects(I); Except Proj := Nil; End;
        If Proj <> Nil Then
        Begin
            ProjPath := '';
            Try ProjPath := Proj.DM_ProjectFullPath; Except ProjPath := ''; End;
            Held := EdKey(ProjPath) = Want;
            J := 0;
            While (Not Held) And (J < Proj.DM_LogicalDocumentCount) Do
            Begin
                Doc := Nil;
                Try Doc := Proj.DM_LogicalDocuments(J); Except Doc := Nil; End;
                If Doc <> Nil Then
                Begin
                    Have := '';
                    Try Have := Doc.DM_FullPath; Except Have := ''; End;
                    If EdKey(Have) = Want Then Held := True;
                End;
                Inc(J);
            End;
            If Held And (ProjPath <> '') Then
            Begin
                If Result <> '' Then Result := Result + '|';
                Result := Result + ProjPath;
            End;
        End;
    End;
End;

Function EdAddPath(List : String; Path : String) : String;
Begin
    Result := List;
    If Path = '' Then Exit;
    If Pos('|' + EdKey(Path) + '|', '|' + EdKey(List) + '|') > 0 Then Exit;
    If Result <> '' Then Result := Result + '|';
    Result := Result + Path;
End;

Function EdResolve(Raw : String; Params : String; Front : String) : String;
Var
    Workspace : IWorkspace;
    Proj : IProject;
    Doc : IDocument;
    Name, ProjPath, Holders, Hit, Full : String;
    I, J, N : Integer;
Begin
    Result := '';
    If Raw = '' Then Exit;
    If EdLooksFull(Raw) Then
    Begin
        Result := StringReplace(Raw, '/', '\', -1);
        Exit;
    End;
    Name := UpperCase(ExtractFileName(Raw));
    Workspace := Nil;
    Try Workspace := GetWorkspace; Except Workspace := Nil; End;
    If Workspace = Nil Then Exit;
    ProjPath := ExtractJsonValue(Params, 'project_path');
    If ProjPath <> '' Then
    Begin
        Proj := OpenProjectAt(Workspace, ProjPath);
        Hit := OnlyDistinctPath(DocPathsNamedIn(Proj, Name, ''));
        If Hit <> '' Then
        Begin
            Result := Hit;
            Exit;
        End;
    End;
    Holders := EdProjectsOf(Front);
    If Holders <> '' Then
    Begin
        N := EdFieldCount(Holders, '|');
        For I := 0 To N - 1 Do
        Begin
            Proj := OpenProjectAt(Workspace, EdPart(Holders, '|', I));
            Result := EdAddPath(Result, OnlyDistinctPath(DocPathsNamedIn(Proj, Name, '')));
        End;
    End;
    If Result <> '' Then Exit;
    For I := -1 To Workspace.DM_ProjectCount - 1 Do
    Begin
        Proj := Nil;
        Try
            If I < 0 Then Proj := Workspace.DM_FreeDocumentsProject
            Else Proj := Workspace.DM_Projects(I);
        Except
            Proj := Nil;
        End;
        If Proj <> Nil Then
        Begin
            For J := 0 To Proj.DM_LogicalDocumentCount - 1 Do
            Begin
                Doc := Nil;
                Try Doc := Proj.DM_LogicalDocuments(J); Except Doc := Nil; End;
                Full := '';
                If Doc <> Nil Then
                Begin
                    Try Full := Doc.DM_FullPath; Except Full := ''; End;
                End;
                If (Full <> '') And (UpperCase(ExtractFileName(Full)) = Name) Then
                Begin
                    Full := EdOpenFullPath(Full);
                    If EdLooksFull(Full) And EdIsOpen(Full) Then
                        Result := EdAddPath(Result, Full);
                End;
            End;
        End;
    End;
End;

Function EdMarkResolved(Raw : String; Age : Integer; Command : String; Params : String;
    Front : String; Session : String) : Integer;
Var
    Paths, One, Note, Projects, Body : String;
    I, N, UseAge : Integer;
Begin
    Result := 0;
    Paths := EdResolve(Raw, Params, Front);
    If Paths = '' Then Exit;
    N := EdFieldCount(Paths, '|');
    Note := '';
    If N > 1 Then
        Note := 'ambiguous name ' + ExtractFileName(Raw)
            + ': every open file of that name was marked';
    For I := 0 To N - 1 Do
    Begin
        One := EdPart(Paths, '|', I);
        If (One <> '') And EdIsOpen(One) Then
        Begin
            UseAge := Age;
            If (UseAge < 0) Or (EdKey(One) <> EdKey(Raw)) Then UseAge := EdAgeNow(One);
            Body := EdBodyOf(EdRecord, EdKey(One));
            Projects := '';
            If (Body = '') Or (EdPart(Body, Chr(2), 6) <> 'E') Then Projects := EdProjectsOf(One);
            EdMark(One, Projects, UseAge, Command, Session, Note);
            Inc(Result);
        End;
    End;
End;

Procedure EdAfterCommand(Command : String; Params : String; Reply : String; Tag : String;
    RequestId : String; SerialBefore : Integer; Front : String; Target : String;
    TargetAge : Integer; FrontAge : Integer);
Var
    Rest, Item, Session : String;
    P, Q, Marked : Integer;
    Done : Boolean;
Begin
    Session := RequestTag(RequestId);
    Rest := EdPending;
    EdPending := '';
    P := Pos(Chr(3), Rest);
    While P > 0 Do
    Begin
        Item := Copy(Rest, 2, P - 2);
        Rest := Copy(Rest, P + 1, Length(Rest));
        Q := Pos(Chr(2), Item);
        If Q > 0 Then
            Marked := EdMarkResolved(Copy(Item, 1, Q - 1),
                EdAgeOf(Copy(Item, Q + 1, Length(Item))), Command, Params, Front, Session);
        P := Pos(Chr(3), Rest);
    End;
    If EdNoteSerial <> SerialBefore Then Exit;
    If Target = '' Then Exit;
    If CommandOnlyLooks(Command) Or CommandLeavesDocuments(Command, Params) Then Exit;
    Done := (Tag = 'EXCEPTION') Or (Pos('"success":true', Copy(Reply, 1, 300)) > 0);
    If Not Done Then Exit;
    Marked := EdMarkResolved(Target, TargetAge, Command, Params, Front, Session);
    If (Marked = 0) And (Front <> '') And (EdKey(Front) <> EdKey(Target)) Then
        Marked := EdMarkResolved(Front, FrontAge, Command, Params, Front, Session);
End;

Procedure EdUnwind(Dummy : Integer);
Var
    SL : TStringList;
    Journal, Tmp, Text, Snapshot, Key, Body : String;
    N : Integer;
    F : TextFile;
Begin
    EdRecord := '';
    EdPending := '';
    EdSeq := 0;
    Journal := EdJournalPath(0);
    Tmp := Journal + '.tmp';
    Text := '';
    SL := TStringList.Create;
    Try
        If FileExists(Journal) Then
        Begin
            If LoadTextFile(SL, Journal) Then Text := SL.Text;
        End
        Else
        Begin
            If FileExists(Tmp) Then
                If LoadTextFile(SL, Tmp) Then Text := SL.Text;
        End;
    Finally
        SL.Free;
    End;
    EdRecord := EdReplay(Text);
    EdQuiet := True;
    Try
        EdRefresh(1);
    Finally
        EdQuiet := False;
    End;
    Try
        AssignFile(F, Tmp);
        Rewrite(F);
        Try
            N := 0;
            Snapshot := EdRecord;
            Key := EdKeyAt(Snapshot, 0);
            While Key <> '' Do
            Begin
                Body := EdBodyOf(Snapshot, Key);
                EdSeq := EdSeq + 1;
                WriteLn(F, EdJournalLine(EdSeq, EdPart(Body, Chr(2), 2),
                    EdPart(Body, Chr(2), 6), Body));
                Inc(N);
                Key := EdKeyAt(Snapshot, N);
            End;
        Finally
            CloseFile(F);
        End;
        If FileExists(Journal) Then DeleteFile(Journal);
        RenameFile(Tmp, Journal);
    Except
        EdJournalFailed := EdJournalFailed + 1;
    End;
End;

Function OwnerRefusal(Path : String; RequestId : String; Command : String) : String;
Var
    Rec, Owner : String;
    Age : Integer;
Begin
    Result := '';
    Rec := OwnerRecord(OwnerKey(Path));
    If Rec = '' Then Exit;
    Owner := OwnerField(Rec, 0);
    If Owner = RequestTag(RequestId) Then Exit;
    Age := OwnerAgeMs(Rec);
    If Age >= OWNER_IDLE_MS Then Exit;
    Result := BuildErrorResponse(RequestId, 'DOCUMENT_IN_USE',
        Command + ' is refused: ' + Path + ' is being edited by another '
        + 'bridge session (' + Owner + ', last ' + OwnerField(Rec, 2) + ' '
        + IntToStr(Age Div 1000) + ' s ago). Nothing was changed. Work on '
        + 'another document, or ask the user: application.claim_document '
        + '(app_claim_document) hands it over when they say so. It is free '
        + 'again when that session releases it (app_release_document) or '
        + 'has left it alone for '
        + IntToStr(OWNER_IDLE_MS Div 60000) + ' minutes.');
End;

Function EnsureFocusProject(Workspace : IWorkspace; Project : IProject; Prj : String) : Boolean;
Var
    I, Pass : Integer;
    D : IDocument;
    P, Holders : String;
    ServerDoc : IServerDocument;
Begin
    Result := FocusedProjectPathIs(Prj);
    If Result Then Exit;
    { A document of this project alone is shown: one already loaded first     }
    { (pass 0), and only when none will do is one opened (pass 1), so moving   }
    { the focus does not load a board for nothing.                             }
    For Pass := 0 To 1 Do
    For I := 0 To Project.DM_LogicalDocumentCount - 1 Do
    Begin
        D := Nil;
        Try D := Project.DM_LogicalDocuments(I); Except D := Nil; End;
        If D = Nil Then Continue;
        P := '';
        Try P := D.DM_FullPath; Except P := ''; End;
        If EnsureDocKind(P) = '' Then Continue;
        Holders := ProjectsHoldingJson(P);
        If Pos('","', Holders) > 0 Then Continue;
        ServerDoc := Nil;
        Try ServerDoc := Client.GetDocumentByPath(P); Except ServerDoc := Nil; End;
        If (ServerDoc = Nil) And (Pass = 1) Then
            If FileExists(P) Then ServerDoc := EnsureOpen(P);
        If ServerDoc = Nil Then Continue;
        Try Client.ShowDocument(ServerDoc); Except End;
        Result := FocusedProjectPathIs(Prj);
        If Result Then Exit;
    End;
End;

Function EnsureTarget(Command : String; Params : String; RequestId : String) : String;
Var
    Doc, Prj, Why, Front : String;
    Workspace : IWorkspace;
    Project : IProject;
    ServerDoc : IServerDocument;
    Opened, Fronted, ProjectOpened, NeedProject : Boolean;
Begin
    Result := '';
    Doc := Trim(ExtractJsonValue(Params, 'target_document'));
    Prj := Trim(ExtractJsonValue(Params, 'target_project'));
    If (Doc = '') And (Prj = '') Then Exit;

    If Doc <> '' Then
    Begin
        Why := EnsurePathProblem(Doc, False);
        If Why <> '' Then
        Begin
            Result := BuildErrorResponse(RequestId, 'BAD_TARGET', 'target_document ' + Doc
                + ': ' + Why + '. Name the document by its full absolute path. Nothing was run.');
            Exit;
        End;
        Why := EnsureKindProblem(Command, Doc);
        If Why <> '' Then
        Begin
            Result := BuildErrorResponse(RequestId, 'KIND_MISMATCH', Command + ' at '
                + Doc + ': ' + Why + '. Nothing was run.');
            Exit;
        End;
    End;
    If Prj <> '' Then
    Begin
        Why := EnsurePathProblem(Prj, True);
        If Why <> '' Then
        Begin
            Result := BuildErrorResponse(RequestId, 'BAD_TARGET', 'target_project ' + Prj
                + ': ' + Why + '. Name the project by its full absolute path. Nothing was run.');
            Exit;
        End;
    End;

    Workspace := Nil;
    Try Workspace := GetWorkspace; Except Workspace := Nil; End;
    If Workspace = Nil Then
    Begin
        Result := BuildErrorResponse(RequestId, 'TARGET_FAILED',
            'No workspace: the target cannot be checked. Nothing was run.');
        Exit;
    End;

    Opened := False;
    Fronted := False;
    ProjectOpened := False;
    Project := Nil;
    If Prj <> '' Then
    Begin
        Project := OpenProjectAt(Workspace, Prj);
        If Project = Nil Then
        Begin
            If Not FileExists(Prj) Then
            Begin
                Result := BuildErrorResponse(RequestId, 'TARGET_NOT_FOUND', 'target_project '
                    + Prj + ' does not exist. Nothing was run.');
                Exit;
            End;
            ResetParameters;
            AddStringParameter('ObjectKind', 'Project');
            AddStringParameter('FileName', Prj);
            RunProcess('WorkspaceManager:OpenObject');
            Try Workspace := GetWorkspace; Except End;
            Project := OpenProjectAt(Workspace, Prj);
            If Project = Nil Then
            Begin
                Result := BuildErrorResponse(RequestId, 'TARGET_FAILED', 'target_project '
                    + Prj + ' did not open. Nothing was run.');
                Exit;
            End;
            ProjectOpened := True;
        End;
    End;

    If Doc <> '' Then
    Begin
        If (Project <> Nil) And Not EnsureMember(Project, Doc) Then
        Begin
            Result := BuildErrorResponse(RequestId, 'NOT_IN_PROJECT', 'target_document '
                + Doc + ' is not a document of ' + Prj + ' (open projects listing it: '
                + ProjectsHoldingJson(Doc) + '). Nothing was run.');
            Exit;
        End;
        ServerDoc := Nil;
        Try ServerDoc := Client.GetDocumentByPath(Doc); Except ServerDoc := Nil; End;
        If ServerDoc = Nil Then
        Begin
            If Project = Nil Then
            Begin
                Result := BuildErrorResponse(RequestId, 'NOT_OPEN', 'target_document ' + Doc
                    + ' is not open. Name its project (target_project) to have it opened'
                    + ' inside it. Nothing was run.');
                Exit;
            End;
            If Not FileExists(Doc) Then
            Begin
                Result := BuildErrorResponse(RequestId, 'TARGET_NOT_FOUND', 'target_document '
                    + Doc + ' is listed by ' + Prj + ' but is not on disk. Nothing was run.');
                Exit;
            End;
            ServerDoc := EnsureOpen(Doc);
            If ServerDoc = Nil Then
            Begin
                Result := BuildErrorResponse(RequestId, 'TARGET_FAILED', 'target_document '
                    + Doc + ' did not open. Nothing was run.');
                Exit;
            End;
            Opened := True;
        End;
        Front := EdFrontPath(0);
        If Not EnsureSame(Front, Doc) Then
        Begin
            Try Client.ShowDocument(ServerDoc); Except End;
            Fronted := True;
            Front := EdFrontPath(0);
        End;
        If Not EnsureSame(Front, Doc) Then
        Begin
            Result := BuildErrorResponse(RequestId, 'WRONG_DOCUMENT', 'target_document ' + Doc
                + ' could not be brought to the front (' + Front + ' is). Nothing was run.');
            Exit;
        End;
    End;

    NeedProject := (Project <> Nil) And ((Doc = '')
        Or (LowerCase(Copy(Trim(Command), 1, 8)) = 'project.'));
    If NeedProject Then
    Begin
        If (Doc = '') Then
        Begin
            If Not FocusedProjectPathIs(Prj) Then Fronted := True;
            If Not EnsureFocusProject(Workspace, Project, Prj) Then
            Begin
                Result := BuildErrorResponse(RequestId, 'WRONG_PROJECT', 'target_project '
                    + Prj + ' could not be made the focused project (no document of it'
                    + ' alone could be brought to the front). Nothing was run.');
                Exit;
            End;
        End;
        If (Doc <> '') And Not FocusedProjectPathIs(Prj) Then
        Begin
            { A file several open projects list leaves Altium on the project      }
            { that was focused before. Focus the named one through a document of }
            { it alone, then show the file again: Altium then stays on it.        }
            EnsureFocusProject(Workspace, Project, Prj);
            Try Client.ShowDocument(ServerDoc); Except End;
            Fronted := True;
            Front := EdFrontPath(0);
            If (Not EnsureSame(Front, Doc)) Or (Not FocusedProjectPathIs(Prj)) Then
            Begin
                Result := BuildErrorResponse(RequestId, 'WRONG_PROJECT', 'target_document '
                    + Doc + ' is listed by several open projects ('
                    + ProjectsHoldingJson(Doc) + ') and Altium could not be brought onto '
                    + Prj + ' with it in front (' + Front + ' is in front). Nothing was run.');
                Exit;
            End;
        End;
    End;

    Result := '"target":' + JsonObj(JsonStr('document', Doc) + ','
        + JsonStr('project', Prj) + ',' + JsonBool('project_opened', ProjectOpened) + ','
        + JsonBool('opened', Opened) + ',' + JsonBool('fronted', Fronted));
End;

{ The timer belongs to this modeless form. Altium regains control between requests. }
Function EdaAiHandle(Command, Params, RequestId : String; Writes : Boolean) : String;
Var
    Target, Front, Checked, Tag : String;
    Before, TargetAge, FrontAge : Integer;
Begin
    Result := '';
    ResetRequestState(0);
    ResetNextStep(0);
    Checked := EnsureTarget(Command, Params, RequestId);
    If Copy(Checked, 1, 1) = '{' Then Begin Result := Checked; Exit; End;
    Front := EdFrontPath(0);
    Target := CommandTarget(Params, Front);
    Result := SavingRefusal(Command, Params, RequestId);
    If (Result = '') And Writes And Not CommandOnlyLooks(Command) Then
        Result := OwnerRefusal(Target, RequestId, Command);
    If Result <> '' Then Exit;
    EdPending := '';
    Before := EdNoteSerial;
    TargetAge := EdAgeNow(Target);
    FrontAge := EdAgeNow(Front);
    Tag := 'OK';
    Try
        Result := EdaAiDispatch(Command, Params, RequestId);
        If Writes And (Target <> '') And Not CommandOnlyLooks(Command) Then
            OwnerSet(OwnerKey(Target), RequestTag(RequestId), Command);
    Except
        Tag := 'EXCEPTION';
        Result := BuildErrorResponse(RequestId, 'SCRIPT_CRASHED', 'Handler raised during dispatch');
    End;
    Try
        EdAfterCommand(Command, Params, Result, Tag, RequestId, Before, Front, Target, TargetAge, FrontAge);
    Except
        Inc(EdJournalFailed);
    End;
    If Not CommandOnlyLooks(Command) Then
    Begin
        Inc(CommandSerial);
        InvalidateCompileCache(0);
    End;
End;

Procedure EdaAiServe(Path, FileId : String);
Var
    Body, Command, Params, Reply, Claimed : String;
Begin
    { The rename races atomically with client withdrawal. Only the winner may act. }
    Claimed := Path + '.claimed';
    If Not RenameFile(Path, Claimed) Then Exit;
    Try
        Body := ReadFileContent(Claimed);
        If (ExtractJsonValue(Body, 'bridge_id') <> BRIDGE_ID)
            Or (ExtractJsonValue(Body, 'script_version') <> SCRIPT_VERSION)
            Or (ExtractJsonValue(Body, 'protocol_version') <> IntToStr(PROTOCOL_VERSION))
            Or (ExtractJsonValue(Body, 'instance') <> EdaAiInstance)
            Or (ExtractJsonValue(Body, 'id') <> FileId) Then
            Reply := BuildErrorResponse(FileId, 'PROTOCOL_VERSION_MISMATCH', 'Bridge identity mismatch')
        Else
        Begin
            Command := ExtractJsonValue(Body, 'command');
            Params := ExtractJsonValue(Body, 'params');
            If Not EdaAiAllowed(Command) Then
                Reply := BuildErrorResponse(FileId, 'NATIVE_VERB_DENIED', 'Unknown command')
            Else
            Begin
                StartProgress(FileId);
                Try
                    Reply := EdaAiHandle(Command, Params, FileId, EdaAiWrites(Command));
                Except
                    Reply := BuildErrorResponse(FileId, 'SCRIPT_CRASHED', 'Error handling request');
                End;
            End;
        End;
        Reply := AppendEnvelopeField(Reply, JsonStr('bridge_id', BRIDGE_ID));
        Reply := AppendEnvelopeField(Reply, JsonStr('script_version', SCRIPT_VERSION));
        Reply := AppendEnvelopeField(Reply, JsonStr('instance', EdaAiInstance));
        WriteResponseFile(FileId, Reply);
    Finally
        EndProgress(FileId);
        DeleteFile(Claimed);
    End;
End;

Procedure EdaAiPollTimer(Sender : TObject);
Var
    Pending : TStringList;
    Name, Prefix, Id : String;
    I : Integer;
Begin
    If EdaAiBusy Or Not Running Then Exit;
    EdaAiBusy := True;
    Pending := TStringList.Create;
    Try
        Prefix := 'eda_ai_request_' + EdaAiInstance + '_';
        FindFiles(WorkspaceDir, Prefix + '*.json', 63, False, Pending);
        For I := 0 To Pending.Count - 1 Do
        Begin
            Name := ExtractFileName(Pending[I]);
            Id := Copy(Name, Length(Prefix) + 1, Length(Name) - Length(Prefix) - 5);
            If IsValidRequestId(Id) Then
            Begin
                EdaAiServe(WorkspaceDir + Name, Id);
                Break;
            End;
        End;
    Finally
        Pending.Free;
        EdaAiBusy := False;
    End;
End;

Procedure EdaAiClose(Sender : TObject; Var Action : TCloseAction);
Begin
    EdaAiPoll.Enabled := False;
    If Running Then DeleteFile(WorkspaceDir + 'eda_ai_host.lock');
    Running := False;
End;

Procedure StartEdaAiPump(Dummy : Integer);
Var
    Token : String;
Begin
    If Running Then Exit;
    EnsureWorkspaceDir(0);
    LoopStartTick := GetTickCount;
    EdaAiInstance := FormatDateTime('yyyymmddhhnnsszzz', Now) + '-' + IntToStr(LoopStartTick) + '-' + IntToStr(EdaAiHost.Handle);
    Token := WorkspaceDir + 'eda_ai_host_' + EdaAiInstance + '.tmp';
    WriteFileContent(Token, EdaAiInstance);
    If Not RenameFile(Token, WorkspaceDir + 'eda_ai_host.lock') Then
    Begin
        DeleteFile(Token);
        ShowMessage('EDA AI Agent bridge workspace is locked. Check the other Altium instance or follow host recovery.');
        Exit;
    End;
    Try
        DocOwners := '';
        CommandSerial := 0;
        EdUnwind(0);
        LoadSavingSwitch(0);
        EdaAiHost.Caption := 'EDA AI Agent Altium ' + EdaAiInstance;
        EdaAiHost.Show;
        Running := True;
        EdaAiPoll.Enabled := True;
    Except
        Running := False;
        DeleteFile(WorkspaceDir + 'eda_ai_host.lock');
        Raise;
    End;
End;
