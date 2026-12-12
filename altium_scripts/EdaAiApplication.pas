{ SPDX-License-Identifier: Apache-2.0 }
{ Copyright (c) 2026 George Saliba <george.saliba@salitronic.com>                                      }
{ Modified by eda-ai-agent contributors for the Altium-only bridge. }

Function App_Ping(RequestId : String) : String;
Var
    Ver, ScriptProjects : String;
    Workspace : IWorkspace;
    Proj : IProject;
    I : Integer;
Begin
    // Return the compiled-in SCRIPT_VERSION so Python can detect a stale
    // Altium script cache. cast_errors surfaces the silent-cast counter
    // (see RecordCastError), non-zero at session end indicates an
    // interface mismatch worth investigating.
    //
    // altium_version rides along because a bug report without it costs a
    // round trip, and twice now the answer changed the diagnosis: two
    // reports of a wedged polling loop were both an Altium far below the
    // versions this is developed against, naming interfaces that build
    // does not declare. It is reported, never acted on: an old build
    // runs most of this toolset perfectly well, and refusing to start
    // would take away the part that works to prevent the part that does
    // not. Empty when the API will not answer, which is itself a fact
    // worth having.
    Ver := '';
    Try
        Ver := Client.GetProductVersion;
    Except
        Ver := '';
    End;
    // Where the script project is open from. Python compares
    // SCRIPT_VERSION against a EdaAiMain.pas it can see, and in a working-tree
    // setup Altium can have the script project open from somewhere else,
    // so the open EdaAiAgent.PrjScr paths go back for it to compare.
    // Read only; a failure costs this field and nothing else.
    ScriptProjects := '';
    Try
        Workspace := GetWorkspace;
        If Workspace <> Nil Then
        Begin
            For I := 0 To Workspace.DM_ProjectCount - 1 Do
            Begin
                Proj := Workspace.DM_Projects(I);
                If Proj = Nil Then Continue;
                If Pos('EDAAIAGENT.PRJSCR', UpperCase(Proj.DM_ProjectFullPath)) > 0 Then
                Begin
                    If ScriptProjects <> '' Then ScriptProjects := ScriptProjects + ',';
                    ScriptProjects := ScriptProjects + '"'
                        + EscapeJsonString(Proj.DM_ProjectFullPath) + '"';
                End;
            End;
        End;
    Except
        ScriptProjects := '';
    End;
    Result := BuildSuccessResponse(RequestId,
        '{"pong":true,"bridge_id":"eda-ai-agent.altium","script_version":"' + SCRIPT_VERSION +
        '","altium_version":"' + EscapeJsonString(Ver) +
        '","protocol_version":' + IntToStr(PROTOCOL_VERSION) +
        ',"cast_errors":' + IntToStr(CastErrorCount) +
        { The folder this loop takes requests from. Two script projects, or }
        { two servers on one machine, are told apart by it: a request only  }
        { reaches the loop whose folder it was written to (issue #94).      }
        ',"workspace_dir":"' + EscapeJsonString(WorkspaceDir) + '"' +
        ',"script_projects":[' + ScriptProjects + ']}');
End;

Function EdOpenFullPath(Path : String) : String;
Var
    ServerDoc : IServerDocument;
Begin
    Result := Path;
    If (Path = '') Or EdLooksFull(Path) Then Exit;
    ServerDoc := Nil;
    Try ServerDoc := Client.GetDocumentByPath(Path); Except ServerDoc := Nil; End;
    If ServerDoc <> Nil Then
    Begin
        Try
            If EdLooksFull(ServerDoc.FileName) Then Result := ServerDoc.FileName;
        Except
        End;
    End;
End;

Function EdDocFields(Path : String; Modified : Boolean) : String;
Var
    Body : String;
    Edited : Boolean;
Begin
    Body := EdBodyOf(EdRecord, EdKey(EdOpenFullPath(Path)));
    Edited := (Body <> '') And (EdPart(Body, Chr(2), 6) = 'E');
    Result := ',' + JsonBool('edited', Edited)
        + ',' + JsonBool('unsaved', Edited Or Modified);
    If Edited Then
        Result := Result + ',' + JsonStr('last_edit', EdPart(Body, Chr(2), 2))
            + ',' + JsonStr('last_command', EdPart(Body, Chr(2), 4));
End;

Function App_GetOpenDocuments(RequestId : String) : String;
Var
    Workspace : IWorkspace;
    Project : IProject;
    Doc : IDocument;
    I, J : Integer;
    Data, DocInfo, FileName, FullPath, Kind, LoadedStr, ModifiedStr : String;
    FirstItem, IsLoaded : Boolean;
Begin
    EdRefresh(0);
    Workspace := GetWorkspace;
    Data := '[';
    FirstItem := True;
    If Workspace <> Nil Then
    Begin
        For I := 0 To Workspace.DM_ProjectCount - 1 Do
        Begin
            Project := Workspace.DM_Projects(I);
            If Project <> Nil Then
            Begin
                For J := 0 To Project.DM_LogicalDocumentCount - 1 Do
                Begin
                    Doc := Project.DM_LogicalDocuments(J);
                    If Doc <> Nil Then
                    Begin
                        If Not FirstItem Then Data := Data + ',';
                        FirstItem := False;
                        FileName := Doc.DM_FileName;
                        Kind := Doc.DM_DocumentKind;

                        // "loaded" means the document is actually resident in
                        // the editor server (SchServer/PCBServer/Client), not
                        // just listed as a project member. Project-scope
                        // queries and modifications only touch loaded sheets;
                        // callers should call load_project_sheets first if
                        // they need to hit every sheet in the project.
                        FullPath := '';
                        Try FullPath := Doc.DM_FullPath; Except FullPath := FileName; End;
                        // Client.GetDocumentByPath resolves any resident doc
                        // (SCH/PCB/OutJob/etc.) to an IServerDocument. nil
                        // means the file is a project member on disk but
                        // hasn't been loaded into the editor.
                        IsLoaded := False;
                        Try
                            If Client.GetDocumentByPath(FullPath) <> Nil Then
                                IsLoaded := True;
                        Except IsLoaded := False; End;
                        If IsLoaded Then LoadedStr := 'true' Else LoadedStr := 'false';

                        // Unsaved state. app_context filters this list on
                        // "modified" to warn about pending edits, so a missing
                        // key made that warning unreachable and every session
                        // read as clean.
                        If DocIsModified(FullPath) Then ModifiedStr := 'true'
                        Else ModifiedStr := 'false';

                        DocInfo := '{"file_name":"' + EscapeJsonString(ExtractFileName(FileName)) + '"';
                        DocInfo := DocInfo + ',"file_path":"' + EscapeJsonString(FullPath) + '"';
                        DocInfo := DocInfo + ',"document_kind":"' + EscapeJsonString(Kind) + '"';
                        DocInfo := DocInfo + ',"loaded":' + LoadedStr;
                        DocInfo := DocInfo + ',"modified":' + ModifiedStr
                            + EdDocFields(FullPath, ModifiedStr = 'true') + '}';
                        Data := Data + DocInfo;
                    End;
                End;
            End;
        End;
    End;
    Data := Data + ']';
    Result := BuildSuccessResponse(RequestId, Data);
End;

Function App_GetActiveDocument(RequestId : String) : String;
Var
    Workspace : IWorkspace;
    Doc : IDocument;
    SchDoc : ISch_Document;
    Board : IPCB_Board;
    View : IServerDocumentView;
    ServerDoc : IServerDocument;
    Data, FileName : String;
Begin
    EdRefresh(0);
    Data := '';
    Workspace := GetWorkspace;
    If Workspace <> Nil Then
    Begin
        Doc := Workspace.DM_FocusedDocument;
        If Doc <> Nil Then
        Begin
            FileName := DocFullPath(Doc);
            Data := '{"file_name":"' + EscapeJsonString(ExtractFileName(FileName)) + '"';
            Data := Data + ',"file_path":"' + EscapeJsonString(FileName) + '"';
            Data := Data + ',"document_kind":"' + EscapeJsonString(Doc.DM_DocumentKind) + '"';
            Data := Data + ',"modified":' + BoolToJsonStr(DocIsModified(FileName))
                + EdDocFields(FileName, DocIsModified(FileName)) + '}';
        End;
    End;

    // DM_FocusedDocument is UI-focus-dependent and returns Nil when no
    // editor window holds focus (e.g. right after a programmatic
    // create/place). The editor's current view names the document on
    // screen, a free library included; the SCH and PCB servers' current
    // documents come last, as they can name a sheet shown earlier.
    If Data = '' Then
    Begin
        ServerDoc := Nil;
        Try
            View := Client.CurrentView;
            If View <> Nil Then ServerDoc := View.OwnerDocument;
        Except ServerDoc := Nil; End;
        If ServerDoc <> Nil Then
        Begin
            FileName := '';
            Try FileName := ServerDoc.FileName; Except End;
            If FileName <> '' Then
            Begin
                Data := '{"file_name":"' + EscapeJsonString(ExtractFileName(FileName)) + '"';
                Data := Data + ',"file_path":"' + EscapeJsonString(FileName) + '"';
                Data := Data + ',"document_kind":"' + EscapeJsonString(ServerDoc.Kind) + '"';
                Data := Data + ',"modified":' + BoolToJsonStr(DocIsModified(FileName))
                + EdDocFields(FileName, DocIsModified(FileName)) + '}';
            End;
        End;
    End;
    If Data = '' Then
    Begin
        SchDoc := Nil;
        Try SchDoc := SchServer.GetCurrentSchDocument; Except SchDoc := Nil; End;
        If SchDoc <> Nil Then
        Begin
            FileName := SchDoc.DocumentName;
            Data := '{"file_name":"' + EscapeJsonString(ExtractFileName(FileName)) + '"';
            Data := Data + ',"file_path":"' + EscapeJsonString(FileName) + '"';
            Data := Data + ',"document_kind":"SCH"';
            Data := Data + ',"modified":' + BoolToJsonStr(DocIsModified(FileName))
                + EdDocFields(FileName, DocIsModified(FileName)) + '}';
        End;
    End;
    If Data = '' Then
    Begin
        Board := Nil;
        Try Board := GetPCBBoardAnywhere(0); Except Board := Nil; End;
        If Board <> Nil Then
        Begin
            FileName := Board.FileName;
            Data := '{"file_name":"' + EscapeJsonString(ExtractFileName(FileName)) + '"';
            Data := Data + ',"file_path":"' + EscapeJsonString(FileName) + '"';
            Data := Data + ',"document_kind":"PCB"';
            Data := Data + ',"modified":' + BoolToJsonStr(DocIsModified(FileName))
                + EdDocFields(FileName, DocIsModified(FileName)) + '}';
        End;
    End;

    If Data = '' Then Data := '{}';
    Result := BuildSuccessResponse(RequestId, Data);
End;

Function PathKey(Path : String) : String;
Begin
    Result := LowerCase(StringReplace(Path, '/', '\', MkSet(rfReplaceAll)));
End;

Function DocBelongsToOpenProject(FilePath : String) : Boolean;
Var
    Workspace : IWorkspace;
    Project : IProject;
    Member : IDocument;
    P, D : Integer;
    Wanted : String;
Begin
    Result := False;
    Workspace := GetWorkspace;
    If Workspace = Nil Then Exit;
    Wanted := PathKey(FilePath);
    P := 0;
    While (Not Result) And (P < Workspace.DM_ProjectCount) Do
    Begin
        Project := Nil;
        Try Project := Workspace.DM_Projects(P); Except Project := Nil; End;
        D := 0;
        While (Project <> Nil) And (Not Result) And (D < Project.DM_LogicalDocumentCount) Do
        Begin
            Member := Nil;
            Try Member := Project.DM_LogicalDocuments(D); Except Member := Nil; End;
            If Member <> Nil Then Result := PathKey(Member.DM_FullPath) = Wanted;
            Inc(D);
        End;
        Inc(P);
    End;
End;

Function App_CloseDocument(Params : String; RequestId : String) : String;
Var
    FilePath : String;
    ServerDoc, Again : IServerDocument;
    WasModified, Discard, KeptByProject, Closed : Boolean;
Begin
    FilePath := ExtractJsonValue(Params, 'file_path');
    Discard := LowerCase(ExtractJsonValue(Params, 'discard')) = 'true';
    If FilePath = '' Then
    Begin
        Result := BuildErrorResponse(RequestId, 'MISSING_PARAM', 'file_path is required');
        Exit;
    End;
    ServerDoc := Client.GetDocumentByPath(FilePath);
    If ServerDoc = Nil Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NOT_LOADED', 'Document not loaded: ' + FilePath);
        Exit;
    End;
    { Asked for a copy opened under a forward-slash path, Altium hands back }
    { the original document, and closing it closed the wrong one (AD 25.8). }
    { Only the document named is closed.                                    }
    If PathKey(ServerDoc.FileName) <> PathKey(FilePath) Then
    Begin
        Result := BuildErrorResponse(RequestId, 'OTHER_DOCUMENT',
            FilePath + ' led to ' + ServerDoc.FileName + ' instead; nothing was '
            + 'closed. A copy opened under a forward-slash path does this: close '
            + 'it from its tab.');
        Exit;
    End;
    WasModified := False;
    Try WasModified := ServerDoc.Modified; Except WasModified := False; End;
    { Changes a tool made through the API do not set Modified; the bridge }
    { keeps its own list of them.                                         }
    If DocWasEdited(FilePath) Then WasModified := True;
    If WasModified And Not Discard Then
    Begin
        Result := BuildErrorResponse(RequestId, 'MODIFIED',
            'The document has unsaved changes, so it was not closed: ' + FilePath);
        Exit;
    End;
    If Discard Then
    Begin
        { Still marked, the close can raise Altium's save prompt. }
        Try ServerDoc.SetModified(False); Except NoteWriteFailed('clear the modified flag before close'); End;
    End;
    Client.CloseDocument(ServerDoc);
    Again := Nil;
    Try Again := Client.GetDocumentByPath(FilePath); Except Again := Nil; End;
    Closed := Again = Nil;
    { Closed by the bridge, edits and all: no longer unsaved, and not lost }
    { either, since the caller chose it (discard).                         }
    If Closed Then ForgetDocEdited(FilePath);
    If Closed Then EdForget(FilePath, 'C');
    KeptByProject := False;
    If Discard And WasModified And (UpperCase(ExtractFileExt(FilePath)) = '.SCHDOC') Then
        KeptByProject := DocBelongsToOpenProject(FilePath);
    Result := BuildSuccessResponse(RequestId, JsonObj(JsonBool('closed', Closed)
        + ',' + JsonBool('discarded', Discard And WasModified And Not KeptByProject)
        + ',' + JsonBool('project_may_hold_edit', KeptByProject)
        + ',' + JsonStr('file_path', FilePath)));
End;

Function App_RunProcess(Params, RequestId : String) : String;
Var
    Spec, Path, Prefix : String;
Begin
    Prefix := 'ObjectKind=Document|FileName=';
    Spec := ExtractJsonValue(Params, 'parameters');
    Path := Copy(Spec, Length(Prefix) + 1, Length(Spec));
    If (ExtractJsonValue(Params, 'process_name') <> 'WorkspaceManager:OpenObject')
        Or (Copy(Spec, 1, Length(Prefix)) <> Prefix) Or (Pos('|', Path) > 0)
        Or (UpperCase(ExtractFileExt(Path)) <> '.PCBDOC')
        Or (Not FileExists(Path)) Then
    Begin
        Result := BuildErrorResponse(RequestId, 'BAD_TARGET', 'Expected a PCB file to reopen');
        Exit;
    End;
    ResetParameters;
    AddStringParameter('ObjectKind', 'Document');
    AddStringParameter('FileName', Path);
    RunProcess('WorkspaceManager:OpenObject');
    Result := BuildSuccessResponse(RequestId, '{"success":true}');
End;

Function OpenProjectAt(Workspace : IWorkspace; ProjectPath : String) : IProject;
Var
    I : Integer;
    Proj : IProject;
    Want, Have : String;
Begin
    Result := Nil;
    Want := UpperCase(CanonicalPathValue('path', ProjectPath));
    For I := 0 To Workspace.DM_ProjectCount - 1 Do
    Begin
        Proj := Nil;
        Try Proj := Workspace.DM_Projects(I); Except End;
        If Proj = Nil Then Continue;
        Have := '';
        Try Have := Proj.DM_ProjectFullPath; Except End;
        If UpperCase(CanonicalPathValue('path', Have)) = Want Then
        Begin
            Result := Proj;
            Exit;
        End;
    End;
End;

Function ProjectsHoldingJson(FilePath : String) : String;
Var
    Workspace : IWorkspace;
    Proj : IProject;
    Doc : IDocument;
    I, J : Integer;
    Want, Have, ProjPath : String;
Begin
    Result := '';
    Workspace := GetWorkspace;
    If Workspace = Nil Then Exit;
    Want := UpperCase(CanonicalPathValue('path', FilePath));
    For I := 0 To Workspace.DM_ProjectCount - 1 Do
    Begin
        Proj := Nil;
        Try Proj := Workspace.DM_Projects(I); Except End;
        If Proj = Nil Then Continue;
        For J := 0 To Proj.DM_LogicalDocumentCount - 1 Do
        Begin
            Doc := Nil;
            Try Doc := Proj.DM_LogicalDocuments(J); Except End;
            If Doc = Nil Then Continue;
            Have := '';
            Try Have := Doc.DM_FullPath; Except End;
            If UpperCase(CanonicalPathValue('path', Have)) = Want Then
            Begin
                ProjPath := '';
                Try ProjPath := Proj.DM_ProjectFullPath; Except End;
                If Result <> '' Then Result := Result + ',';
                Result := Result + '"' + EscapeJsonString(ProjPath) + '"';
                Break;
            End;
        End;
    End;
End;

Function EnsurePathProblem(P : String; IsProject : Boolean) : String;
Var
    I : Integer;
    Ext, Padded : String;
Begin
    Result := '';
    If Length(P) < 4 Then
    Begin
        Result := 'not an absolute path';
        Exit;
    End;
    If Pos('/', P) > 0 Then
    Begin
        Result := 'forward slashes: write it with back slashes';
        Exit;
    End;
    If Not (((Copy(P, 2, 2) = ':\') And (Pos(UpperCase(Copy(P, 1, 1)),
            'ABCDEFGHIJKLMNOPQRSTUVWXYZ') > 0)) Or (Copy(P, 1, 2) = '\\')) Then
    Begin
        Result := 'not an absolute path (a drive letter or \\server\share first)';
        Exit;
    End;
    Padded := P + '\';
    If (Pos('\..\', Padded) > 0) Or (Pos('\.\', Padded) > 0) Then
    Begin
        Result := 'a . or .. part: write the path out in full';
        Exit;
    End;
    For I := 1 To Length(P) - 1 Do
        If (Copy(P, I, 1) = '~') And (Pos(Copy(P, I + 1, 1), '0123456789') > 0) Then
        Begin
            Result := 'a short 8.3 spelling: write the long path';
            Exit;
        End;
    Ext := LowerCase(ExtractFileExt(P));
    If IsProject Then
    Begin
        If Not ((Copy(Ext, 1, 4) = '.prj') Or (Ext = '.libpkg')) Then
            Result := 'not a project file (.PrjPcb, .PrjScr, .LibPkg ...)';
        Exit;
    End;
    If Ext = '' Then Result := 'no file extension';
End;

Function EnsureKindProblem(Command : String; Doc : String) : String;
Var
    Category, Ext : String;
Begin
    Result := '';
    Category := LowerCase(Trim(Command));
    If Pos('.', Category) > 0 Then Category := Copy(Category, 1, Pos('.', Category) - 1);
    Ext := LowerCase(ExtractFileExt(Doc));
    If (Category = 'pcb') And Not ((Ext = '.pcbdoc') Or (Ext = '.pcblib')) Then
        Result := 'a pcb. command needs a .PcbDoc (or a .PcbLib)';
    If (Category = 'library') And Not ((Ext = '.pcblib') Or (Ext = '.schlib')) Then
        Result := 'a library. command needs a .PcbLib or a .SchLib';
End;

Function EnsureDocKind(Doc : String) : String;
Var
    Ext : String;
Begin
    Result := '';
    Ext := LowerCase(ExtractFileExt(Doc));
    If Ext = '.pcbdoc' Then Result := 'PCB';
    If Ext = '.schdoc' Then Result := 'SCH';
    If Ext = '.pcblib' Then Result := 'PCBLIB';
    If Ext = '.schlib' Then Result := 'SCHLIB';
End;

Function EnsureSame(A : String; B : String) : Boolean;
Begin
    Result := (A <> '') And (UpperCase(CanonicalPathValue('path', A))
        = UpperCase(CanonicalPathValue('path', B)));
End;

Function EnsureFrontPath(Dummy : Integer) : String;
Var
    View : IServerDocumentView;
Begin
    Result := '';
    Try
        View := Client.CurrentView;
        If View <> Nil Then Result := View.OwnerDocument.FileName;
    Except Result := ''; End;
End;

Function EnsureMember(Project : IProject; Doc : String) : Boolean;
Var
    I : Integer;
    D : IDocument;
    P : String;
Begin
    Result := False;
    If Project = Nil Then Exit;
    For I := 0 To Project.DM_LogicalDocumentCount - 1 Do
    Begin
        D := Nil;
        Try D := Project.DM_LogicalDocuments(I); Except D := Nil; End;
        If D = Nil Then Continue;
        P := '';
        Try P := D.DM_FullPath; Except P := ''; End;
        If EnsureSame(P, Doc) Then
        Begin
            Result := True;
            Exit;
        End;
    End;
End;

Function EnsureOpen(Doc : String) : IServerDocument;
Var
    Kind : String;
Begin
    Result := Nil;
    Kind := EnsureDocKind(Doc);
    If Kind <> '' Then
    Begin
        Try Client.OpenDocument(Kind, Doc); Except End;
    End;
    If Kind = '' Then
    Begin
        ResetParameters;
        AddStringParameter('ObjectKind', 'Document');
        AddStringParameter('FileName', Doc);
        RunProcess('WorkspaceManager:OpenObject');
    End;
    Try Result := Client.GetDocumentByPath(Doc); Except Result := Nil; End;
End;

Function EnsureProjectIsOpen(Prj : String) : Boolean;
Var
    Workspace : IWorkspace;
Begin
    Result := False;
    Workspace := Nil;
    Try Workspace := GetWorkspace; Except Workspace := Nil; End;
    If Workspace <> Nil Then Result := OpenProjectAt(Workspace, Prj) <> Nil;
End;

Function EnsureProjectOpen(Prj : String) : IProject;
Var
    Workspace : IWorkspace;
Begin
    Result := Nil;
    Workspace := Nil;
    Try Workspace := GetWorkspace; Except Workspace := Nil; End;
    If Workspace = Nil Then Exit;
    Result := OpenProjectAt(Workspace, Prj);
    If Result <> Nil Then Exit;
    If Not FileExists(Prj) Then Exit;
    ResetParameters;
    AddStringParameter('ObjectKind', 'Project');
    AddStringParameter('FileName', Prj);
    RunProcess('WorkspaceManager:OpenObject');
    Try Workspace := GetWorkspace; Except Workspace := Nil; End;
    If Workspace <> Nil Then Result := OpenProjectAt(Workspace, Prj);
End;

Function App_SetActiveDocument(Params : String; RequestId : String) : String;
Var
    Doc, Prj, Why, Front : String;
    Project : IProject;
    ServerDoc : IServerDocument;
    Opened, ProjectOpened : Boolean;
Begin
    Doc := Trim(ExtractJsonValue(Params, 'file_path'));
    Prj := Trim(ExtractJsonValue(Params, 'project_path'));
    { A bare file name still names a document when exactly one open       }
    { document carries it; two files of that name are refused below.       }
    If (Doc <> '') And (Pos('\', Doc) = 0) And (Pos('/', Doc) = 0) Then
    Begin
        Front := ResolveLoadedDocPath(Doc);
        If Front = '' Then
        Begin
            Result := BuildErrorResponse(RequestId, 'BAD_TARGET', 'file_path ' + Doc
                + ': no open document, or more than one, has that file name. Name it by'
                + ' its full absolute path (application.get_project_files lists a'
                + ' project''s documents).');
            Exit;
        End;
        Doc := Front;
    End;
    Why := EnsurePathProblem(Doc, False);
    If Why <> '' Then
    Begin
        Result := BuildErrorResponse(RequestId, 'BAD_TARGET', 'file_path ' + Doc + ': ' + Why
            + '. Name the document by its full absolute path (application.get_project_files'
            + ' lists a project''s documents).');
        Exit;
    End;
    Opened := False;
    ProjectOpened := False;
    Project := Nil;
    If Prj <> '' Then
    Begin
        Why := EnsurePathProblem(Prj, True);
        If Why <> '' Then
        Begin
            Result := BuildErrorResponse(RequestId, 'BAD_TARGET', 'project_path ' + Prj + ': '
                + Why + '. Name the project by its full absolute path.');
            Exit;
        End;
        ProjectOpened := Not EnsureProjectIsOpen(Prj);
        Project := EnsureProjectOpen(Prj);
        If Project = Nil Then
        Begin
            Result := BuildErrorResponse(RequestId, 'TARGET_FAILED', 'project ' + Prj
                + ' is not open and did not open.');
            Exit;
        End;
        If Not EnsureMember(Project, Doc) Then
        Begin
            Result := BuildErrorResponse(RequestId, 'NOT_IN_PROJECT', Doc
                + ' is not a document of ' + Prj + ' (open projects listing it: '
                + ProjectsHoldingJson(Doc) + ').');
            Exit;
        End;
    End;
    ServerDoc := Nil;
    Try ServerDoc := Client.GetDocumentByPath(Doc); Except ServerDoc := Nil; End;
    If ServerDoc = Nil Then
    Begin
        If Project = Nil Then
        Begin
            Result := BuildErrorResponse(RequestId, 'NOT_LOADED', 'Document not loaded: '
                + Doc + '. Name its project (project_path) to have it opened inside it.');
            Exit;
        End;
        If Not FileExists(Doc) Then
        Begin
            Result := BuildErrorResponse(RequestId, 'TARGET_NOT_FOUND', Doc
                + ' is listed by ' + Prj + ' but is not on disk.');
            Exit;
        End;
        ServerDoc := EnsureOpen(Doc);
        If ServerDoc = Nil Then
        Begin
            Result := BuildErrorResponse(RequestId, 'TARGET_FAILED', Doc + ' did not open.');
            Exit;
        End;
        Opened := True;
    End;
    Try Client.ShowDocument(ServerDoc); Except End;
    Front := EnsureFrontPath(0);
    If Not EnsureSame(Front, Doc) Then
    Begin
        Result := BuildErrorResponse(RequestId, 'WRONG_DOCUMENT', Doc
            + ' could not be brought to the front (' + Front + ' is).');
        Exit;
    End;
    Result := BuildSuccessResponse(RequestId, '{"success":true,'
        + JsonStr('file_path', ServerDoc.FileName) + ',' + JsonStr('project_path', Prj) + ','
        + JsonBool('opened', Opened) + ',' + JsonBool('project_opened', ProjectOpened) + '}');
End;

Function App_SaveDocument(Params : String; RequestId : String) : String;
Var
    FilePath, Reason : String;
    ServerDoc : IServerDocument;
    WasModified, Saved : Boolean;
    AgeBefore, AgeAfter : Integer;
Begin
    FilePath := ExtractJsonValue(Params, 'file_path');
    If FilePath = '' Then FilePath := CurrentFocusedDocPath(0);
    If FilePath = '' Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NO_DOCUMENT',
            'No file_path given and no document is focused');
        Exit;
    End;
    ServerDoc := Nil;
    Try ServerDoc := Client.GetDocumentByPath(FilePath); Except End;
    If ServerDoc = Nil Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NOT_OPEN',
            FilePath + ' is not open in Altium, so it holds no unsaved edits');
        Exit;
    End;

    WasModified := False;
    Try WasModified := ServerDoc.Modified; Except End;
    { Edits made through the API leave Modified False; the bridge's own   }
    { record of them counts too, as it does when a document is closed.    }
    If DocWasEdited(FilePath) Then WasModified := True;
    AgeBefore := -1;
    Try If FileExists(FilePath) Then AgeBefore := FileAge(FilePath); Except End;
    Try ServerDoc.SetModified(True); Except { the file age below decides } End;
    Try ServerDoc.DoFileSave(''); Except { the file age below decides } End;
    AgeAfter := -1;
    Try If FileExists(FilePath) Then AgeAfter := FileAge(FilePath); Except End;
    Saved := (AgeAfter >= 0) And (AgeAfter > AgeBefore);
    { Written, so a later stop has nothing of this edit left to save. }
    If Saved Then ForgetDocEdited(FilePath);
    If Saved Then EdForget(FilePath, 'S');

    Reason := '';
    If Not Saved Then
        Reason := 'The file did not get newer. Altium declines a save while a '
            + 'command is active in the editor, which an abandoned edit can '
            + 'leave behind with nothing on screen, and a read-only folder '
            + 'refuses it. File ages tick every two seconds, so a save right '
            + 'after another can also read as not written: try again.';

    Result := BuildSuccessResponse(RequestId,
        '{"file_path":"' + EscapeJsonString(FilePath) + '"'
        + ',"saved":' + BoolToJsonStr(Saved)
        + ',"was_modified":' + BoolToJsonStr(WasModified)
        + ',"reason":"' + EscapeJsonString(Reason) + '"}');
End;

Function App_ExitActiveCommand(RequestId : String) : String;
Var
    PcbOk, SchOk : Boolean;
    DirtyBefore, DirtyAfter, I : Integer;
Begin
    DirtyBefore := CountDirtyDocuments(0);

    { REPEATED, because PreProcess NESTS and one leak is not the only shape.  }
    { A single PostProcess was measured NOT to clear a real stuck state, and  }
    { the depth cannot be queried through the API, so the only way down is to }
    { unwind further than any plausible leak. Calling it with nothing         }
    { outstanding is harmless, which is the whole basis of the one-line       }
    { remedy in ExitActiveCommand.vbs.                                        }
    PcbOk := False;
    For I := 1 To 8 Do
        Try
            PCBServer.PostProcess;
            PcbOk := True;
        Except End;
    { Raw calls on purpose, past the PcbEndEdit count, which now matches. }
    PcbEditDepth := 0;
    SchEditOpen := '|';
    SchHeld := False;

    { The schematic server keeps its own transaction, and a SchLib handler    }
    { can die the same way, so close that too. Its PostProcess takes the      }
    { document, and Nil means "whatever is current".                          }
    SchOk := False;
    Try
        SchServer.ProcessControl.PostProcess(SchServer.GetCurrentSchDocument, '');
        SchOk := True;
    Except End;

    DirtyAfter := CountDirtyDocuments(0);

    Result := BuildSuccessResponse(RequestId,
        '{"pcb_post_process":' + BoolToJsonStr(PcbOk)
        + ',"sch_post_process":' + BoolToJsonStr(SchOk)
        + ',"dirty_before":' + IntToStr(DirtyBefore)
        + ',"dirty_after":' + IntToStr(DirtyAfter)
        + ',"note":"this closes a transaction left open by a handler that '
        + 'died between PreProcess and PostProcess. It does not itself save '
        + 'anything: call app_save_all afterwards and check still_dirty."}');
End;

Function App_DocumentOwners(RequestId : String) : String;
Var
    Rest, Rec, Path, Items, Response : String;
    P, Q, Age : Integer;
Begin
    Items := '';
    Rest := DocOwners;
    P := Pos(Chr(1), Rest);
    While P > 0 Do
    Begin
        Rest := Copy(Rest, P + 1, Length(Rest));
        Q := Pos(Chr(2), Rest);
        If Q = 0 Then Break;
        Path := Copy(Rest, 1, Q - 1);
        Rec := OwnerRecord(Path);
        If Rec <> '' Then
        Begin
            Age := OwnerAgeMs(Rec);
            If Items <> '' Then Items := Items + ',';
            Items := Items + JsonObj(JsonStr('document', Path) + ','
                + JsonStr('session', OwnerField(Rec, 0)) + ','
                + JsonStr('last_command', OwnerField(Rec, 2)) + ','
                + JsonInt('seconds_since_write', Age Div 1000) + ','
                + JsonBool('held', Age < OWNER_IDLE_MS) + ','
                + JsonBool('yours', OwnerField(Rec, 0) = RequestTag(RequestId)));
        End;
        P := Pos(Chr(1), Rest);
    End;
    Response := BuildSuccessResponse(RequestId, JsonObj(
        JsonRaw('documents', '[' + Items + ']') + ','
        + JsonStr('session', RequestTag(RequestId)) + ','
        + JsonInt('idle_release_seconds', OWNER_IDLE_MS Div 1000)));
    Result := Response;
End;

Function App_ClaimDocument(Params, RequestId : String) : String;
Var
    Path, Key, Rec, Before, Response : String;
Begin
    Path := ExtractJsonValue(Params, 'file_path');
    If Path = '' Then
    Begin
        Response := BuildErrorResponse(RequestId, 'MISSING_PARAM', 'file_path is required');
        Result := Response;
        Exit;
    End;
    Key := OwnerKey(Path);
    Rec := OwnerRecord(Key);
    Before := '';
    If Rec <> '' Then Before := OwnerField(Rec, 0);
    OwnerSet(Key, RequestTag(RequestId), 'claimed');
    Response := BuildSuccessResponse(RequestId, JsonObj(
        JsonStr('document', Path) + ','
        + JsonStr('session', RequestTag(RequestId)) + ','
        + JsonStr('previous_owner', Before)));
    Result := Response;
End;

Function OwnerKeyHeldBy(Tag : String) : String;
Var
    Rest, Key, Rec : String;
    P, Q : Integer;
Begin
    Result := '';
    Rest := DocOwners;
    P := Pos(Chr(1), Rest);
    While P > 0 Do
    Begin
        Rest := Copy(Rest, P + 1, Length(Rest));
        Q := Pos(Chr(2), Rest);
        If Q = 0 Then Exit;
        Key := Copy(Rest, 1, Q - 1);
        Rec := OwnerRecord(Key);
        If (Rec <> '') And (OwnerField(Rec, 0) = Tag) Then
        Begin
            Result := Key;
            Exit;
        End;
        P := Pos(Chr(1), Rest);
    End;
End;

Function App_ReleaseDocument(Params, RequestId : String) : String;
Var
    Path, Key, Rec, Tag, Owner, Items : String;
    N : Integer;
Begin
    Tag := RequestTag(RequestId);
    Path := ExtractJsonValue(Params, 'file_path');
    If Path = '' Then
    Begin
        Items := '';
        N := 0;
        Key := OwnerKeyHeldBy(Tag);
        While (Key <> '') And (N < 10000) Do
        Begin
            OwnerDrop(Key);
            If Items <> '' Then Items := Items + ',';
            Items := Items + '"' + EscapeJsonString(Key) + '"';
            N := N + 1;
            Key := OwnerKeyHeldBy(Tag);
        End;
        Result := BuildSuccessResponse(RequestId, JsonObj(
            JsonRaw('released', '[' + Items + ']') + ','
            + JsonStr('session', Tag)));
        Exit;
    End;
    Key := OwnerKey(Path);
    Rec := OwnerRecord(Key);
    If Rec = '' Then
    Begin
        Result := BuildSuccessResponse(RequestId, JsonObj(
            JsonRaw('released', '[]') + ','
            + JsonStr('session', Tag) + ','
            + JsonStr('note', Path + ' was held by no session.')));
        Exit;
    End;
    Owner := OwnerField(Rec, 0);
    If Owner <> Tag Then
    Begin
        Result := BuildErrorResponse(RequestId, 'NOT_YOURS',
            Path + ' is held by another bridge session (' + Owner
            + '), not this one, so it was left alone. Taking it over is '
            + 'app_claim_document, when the user says so.');
        Exit;
    End;
    OwnerDrop(Key);
    Result := BuildSuccessResponse(RequestId, JsonObj(
        JsonRaw('released', '["' + EscapeJsonString(Key) + '"]') + ','
        + JsonStr('session', Tag)));
End;

Function EdEntryJson(Body : String) : String;
Var
    Path, Projects, List, One : String;
    I, N : Integer;
Begin
    Path := EdPart(Body, Chr(2), 0);
    Projects := EdPart(Body, Chr(2), 1);
    List := '';
    If Projects <> '' Then
    Begin
        N := EdFieldCount(Projects, '|');
        For I := 0 To N - 1 Do
        Begin
            One := EdPart(Projects, '|', I);
            If One <> '' Then
            Begin
                If List <> '' Then List := List + ',';
                List := List + '"' + EscapeJsonString(One) + '"';
            End;
        End;
    End;
    Result := JsonObj(JsonStr('file_path', Path) + ','
        + JsonRaw('projects', '[' + List + ']') + ','
        + JsonStr('last_edit', EdPart(Body, Chr(2), 2)) + ','
        + JsonStr('last_command', EdPart(Body, Chr(2), 4)) + ','
        + JsonStr('session', EdPart(Body, Chr(2), 5)) + ','
        + JsonInt('file_age_then', EdAgeOf(EdPart(Body, Chr(2), 3))) + ','
        + JsonInt('file_age_now', EdAgeNow(Path)) + ','
        + JsonBool('open', EdIsOpen(Path)) + ','
        + JsonStr('note', EdPart(Body, Chr(2), 7)));
End;

Function EdEntryWanted(Body : String; FileKey : String; ProjectKey : String) : Boolean;
Var
    Projects : String;
    I, N : Integer;
Begin
    Result := True;
    If (FileKey <> '') And (EdKey(EdPart(Body, Chr(2), 0)) <> FileKey) Then Result := False;
    If Result And (ProjectKey <> '') Then
    Begin
        Result := False;
        Projects := EdPart(Body, Chr(2), 1);
        N := EdFieldCount(Projects, '|');
        For I := 0 To N - 1 Do
            If EdKey(EdPart(Projects, '|', I)) = ProjectKey Then Result := True;
    End;
End;

Function App_GetEditedDocuments(Params : String; RequestId : String) : String;
Var
    FileKey, ProjectKey, Key, Body, Docs, Lost : String;
    N : Integer;
Begin
    EdRefresh(0);
    FileKey := EdKey(ExtractJsonValue(Params, 'file_path'));
    ProjectKey := EdKey(ExtractJsonValue(Params, 'project_path'));
    Docs := '';
    Lost := '';
    N := 0;
    Key := EdKeyAt(EdRecord, 0);
    While Key <> '' Do
    Begin
        Body := EdBodyOf(EdRecord, Key);
        If EdEntryWanted(Body, FileKey, ProjectKey) Then
        Begin
            If EdPart(Body, Chr(2), 6) = 'E' Then
            Begin
                If Docs <> '' Then Docs := Docs + ',';
                Docs := Docs + EdEntryJson(Body);
            End
            Else
            Begin
                If Lost <> '' Then Lost := Lost + ',';
                Lost := Lost + EdEntryJson(Body);
            End;
        End;
        Inc(N);
        Key := EdKeyAt(EdRecord, N);
    End;
    Result := BuildSuccessResponse(RequestId, JsonObj(
        JsonRaw('documents', '[' + Docs + ']') + ','
        + JsonRaw('lost', '[' + Lost + ']') + ','
        + JsonStr('journal', EdJournalPath(0)) + ','
        + JsonInt('journal_write_failures', EdJournalFailed)));
End;
