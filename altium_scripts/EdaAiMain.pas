{ SPDX-License-Identifier: Apache-2.0 }
{ Copyright (c) 2026 George Saliba <george.saliba@salitronic.com>                                      }
{ Modified by eda-ai-agent contributors for the Altium-only bridge. }

Const
    BRIDGE_ID = 'eda-ai-agent.altium';
    SCRIPT_VERSION = 'eda-ai-agent.1';
    MechScanLimit = 64;
    PROTOCOL_VERSION = 2;
    OWNER_IDLE_MS = 600000;
    SAVING_FILE = 'eda_ai_saving.json';
    PROJECT_LISTED_FILE = 'eda_ai_project_members.txt';

Var
    EdaAiInstance : String;
    EdaAiBusy : Boolean;
    WorkspaceDir : String;
    Running : Boolean;
    LastErrorId, LastErrorCode, LastErrorMsg : String;
    LastCompileTick : Cardinal;
    WriteSerial : Integer;
    CommandSerial : Integer;
    LoopStartTick : Cardinal;
    EditedDocs : String;
    EdRecord : String;
    EdPending : String;
    EdNoteSerial : Integer;
    EdSeq : Integer;
    EdJournalFailed : Integer;
    EdQuiet : Boolean;
    DocOwners : String;
    ProjectListed : String;
    ProjectListedRead : String;
    SavingOff : Boolean;
    SavesHeld : Integer;
    HeldFiles : String;
    LastCompiledProject : IProject;
    SheetsSeen : Integer;
    SheetsSkipped : Integer;
    WritesFailed : Integer;
    WritesFailedAt : String;
    BoardFallbackPath : String;
    BoardFallbackFrom : String;
    BoardMissWhy : String;
    PcbEditDepth : Integer;
    SchEditOpen : String;
    SchBulkHold : Boolean;
    SchHeld : Boolean;
    LibScopeName : String;
    LibScopePart : Integer;
    CastErrorCount : Integer;
    JsonIdxDoc0, JsonIdxDoc1, JsonIdxDoc2, JsonIdxDoc3 : String;
    JsonIdx0, JsonIdx1, JsonIdx2, JsonIdx3 : String;
    JsonIdxNext : Integer;
    JsonNestedSeen : String;
    RowsProfOn : Boolean;
    RowsProfText : String;
    RowsProfTick : Integer;
    RowsProfStartTick : Integer;

Procedure InvalidateCompileCache(Dummy : Integer);
Begin
    LastCompileTick := 0;
    LastCompiledProject := Nil;
End;

Procedure NoteDocEdited(FilePath : String);
Var
    Key : String;
    Age : Integer;
Begin
    WriteSerial := WriteSerial + 1;
    If FilePath = '' Then Exit;
    Key := '|' + UpperCase(ExtractFileName(FilePath)) + '|';
    If Pos(Key, EditedDocs) = 0 Then EditedDocs := EditedDocs + Key;
    { The full-path record (EdRecord) takes the path as the handler gave   }
    { it; the dispatcher resolves it once the command is done             }
    { (EdAfterCommand). The file's age is taken now, before any save the   }
    { handler makes after its edit, so that save reads as one.            }
    EdNoteSerial := EdNoteSerial + 1;
    If Pos(Chr(1) + FilePath + Chr(2), EdPending) = 0 Then
    Begin
        Age := -1;
        Try
            If FileExists(FilePath) Then Age := FileAge(FilePath);
        Except
            Age := -1;
        End;
        EdPending := EdPending + Chr(1) + FilePath + Chr(2) + IntToStr(Age) + Chr(3);
    End;
End;

Function OwnerKey(Path : String) : String;
Begin
    Result := UpperCase(Trim(StringReplace(Path, '/', '\', -1)));
End;

Function OwnerRecord(Key : String) : String;
Var
    P, E : Integer;
    Rest : String;
Begin
    Result := '';
    If Key = '' Then Exit;
    P := Pos(Chr(1) + Key + Chr(2), DocOwners);
    If P = 0 Then Exit;
    Rest := Copy(DocOwners, P + Length(Key) + 2, Length(DocOwners));
    E := Pos(Chr(3), Rest);
    If E = 0 Then Exit;
    Result := Copy(Rest, 1, E - 1);
End;

Function OwnerField(Rec : String; I : Integer) : String;
Var
    N, P : Integer;
Begin
    Result := '';
    For N := 0 To I - 1 Do
    Begin
        P := Pos(Chr(2), Rec);
        If P = 0 Then Exit;
        Rec := Copy(Rec, P + 1, Length(Rec));
    End;
    P := Pos(Chr(2), Rec);
    If P = 0 Then Result := Rec
    Else Result := Copy(Rec, 1, P - 1);
End;

Procedure OwnerDrop(Key : String);
Var
    P, E : Integer;
    Rest : String;
Begin
    If Key = '' Then Exit;
    P := Pos(Chr(1) + Key + Chr(2), DocOwners);
    If P = 0 Then Exit;
    Rest := Copy(DocOwners, P, Length(DocOwners));
    E := Pos(Chr(3), Rest);
    If E > 0 Then
        DocOwners := Copy(DocOwners, 1, P - 1) + Copy(Rest, E + 1, Length(Rest));
End;

Procedure OwnerSet(Key : String; Tag : String; Command : String);
Begin
    If Key = '' Then Exit;
    OwnerDrop(Key);
    DocOwners := DocOwners + Chr(1) + Key + Chr(2) + Tag + Chr(2)
        + IntToStr(GetTickCount) + Chr(2) + Command + Chr(3);
End;

Function RequestTag(RequestId : String) : String;
Var
    P : Integer;
Begin
    P := Pos('-', RequestId);
    If P > 1 Then Result := LowerCase(Copy(RequestId, 1, P - 1))
    Else Result := LowerCase(RequestId);
End;

Function OwnerAgeMs(Rec : String) : Integer;
Var
    Tick : Integer;
Begin
    Tick := StrToIntDef(OwnerField(Rec, 1), 0);
    If (Tick = 0) Or (GetTickCount < Tick) Then Result := 0
    Else Result := GetTickCount - Tick;
End;

Function DocWasEdited(FilePath : String) : Boolean;
Begin
    Result := False;
    If FilePath = '' Then Exit;
    Result := Pos('|' + UpperCase(ExtractFileName(FilePath)) + '|', EditedDocs) > 0;
End;

Procedure ForgetDocEdited(FilePath : String);
Var
    Key : String;
    P : Integer;
Begin
    If FilePath = '' Then Exit;
    Key := '|' + UpperCase(ExtractFileName(FilePath)) + '|';
    P := Pos(Key, EditedDocs);
    If P > 0 Then
        EditedDocs := Copy(EditedDocs, 1, P - 1)
            + Copy(EditedDocs, P + Length(Key), Length(EditedDocs));
End;

Function EdKey(Path : String) : String;
Begin
    Result := UpperCase(Trim(StringReplace(Path, '/', '\', -1)));
End;

Function EdPart(Text : String; Sep : String; I : Integer) : String;
Var
    N, P : Integer;
Begin
    Result := '';
    For N := 1 To I Do
    Begin
        P := Pos(Sep, Text);
        If P = 0 Then Exit;
        Text := Copy(Text, P + 1, Length(Text));
    End;
    P := Pos(Sep, Text);
    If P = 0 Then Result := Text
    Else Result := Copy(Text, 1, P - 1);
End;

Function EdFieldCount(Text : String; Sep : String) : Integer;
Var
    P : Integer;
Begin
    Result := 1;
    P := Pos(Sep, Text);
    While P > 0 Do
    Begin
        Inc(Result);
        Text := Copy(Text, P + 1, Length(Text));
        P := Pos(Sep, Text);
    End;
End;

Function EdClean(S : String) : String;
Begin
    Result := StringReplace(S, Chr(1), ' ', -1);
    Result := StringReplace(Result, Chr(2), ' ', -1);
    Result := StringReplace(Result, Chr(3), ' ', -1);
    Result := StringReplace(Result, Chr(9), ' ', -1);
    Result := StringReplace(Result, Chr(10), ' ', -1);
    Result := StringReplace(Result, Chr(13), ' ', -1);
End;

Function EdBody(Path, Projects, Edited, Age, Command, Session, State, Note : String) : String;
Begin
    Result := EdClean(StringReplace(Path, '/', '\', -1)) + Chr(2)
        + EdClean(Projects) + Chr(2) + EdClean(Edited) + Chr(2)
        + EdClean(Age) + Chr(2) + EdClean(Command) + Chr(2)
        + EdClean(Session) + Chr(2) + EdClean(State) + Chr(2) + EdClean(Note);
End;

Function EdBodyOf(Store : String; Key : String) : String;
Var
    P, E : Integer;
    Rest : String;
Begin
    Result := '';
    If Key = '' Then Exit;
    P := Pos(Chr(1) + Key + Chr(2), Store);
    If P = 0 Then Exit;
    Rest := Copy(Store, P + Length(Key) + 2, Length(Store));
    E := Pos(Chr(3), Rest);
    If E = 0 Then Exit;
    Result := Copy(Rest, 1, E - 1);
End;

Function EdWithout(Store : String; Key : String) : String;
Var
    P, E : Integer;
    Rest : String;
Begin
    Result := Store;
    If Key = '' Then Exit;
    P := Pos(Chr(1) + Key + Chr(2), Store);
    If P = 0 Then Exit;
    Rest := Copy(Store, P, Length(Store));
    E := Pos(Chr(3), Rest);
    If E = 0 Then Exit;
    Result := Copy(Store, 1, P - 1) + Copy(Rest, E + 1, Length(Rest));
End;

Function EdWith(Store : String; Key : String; Body : String) : String;
Begin
    Result := EdWithout(Store, Key) + Chr(1) + Key + Chr(2) + Body + Chr(3);
End;

Function EdKeyAt(Store : String; N : Integer) : String;
Var
    I, P : Integer;
Begin
    Result := '';
    For I := 0 To N Do
    Begin
        P := Pos(Chr(1), Store);
        If P = 0 Then Exit;
        Store := Copy(Store, P + 1, Length(Store));
    End;
    P := Pos(Chr(2), Store);
    If P = 0 Then Exit;
    Result := Copy(Store, 1, P - 1);
End;

Function EdAgeOf(S : String) : Integer;
Var
    I, First : Integer;
Begin
    Result := -1;
    S := Trim(S);
    If S = '' Then Exit;
    First := 1;
    If Copy(S, 1, 1) = '-' Then First := 2;
    If (Length(S) < First) Or (Length(S) - First + 1 > 10) Then Exit;
    For I := First To Length(S) Do
        If (Copy(S, I, 1) < '0') Or (Copy(S, I, 1) > '9') Then Exit;
    If (Length(S) - First + 1 = 10) And (Copy(S, First, 1) <> '1') Then Exit;
    Result := StrToIntDef(S, -1);
End;

Function EdAgeNow(Path : String) : Integer;
Begin
    Result := -1;
    If Path = '' Then Exit;
    Try
        If FileExists(Path) Then Result := FileAge(Path);
    Except
        Result := -1;
    End;
End;

Function EdStamp(Dummy : Integer) : String;
Begin
    Result := '';
    Try Result := FormatDateTime('yyyy-mm-dd hh:nn:ss', Now); Except End;
End;

Function EdLooksFull(Path : String) : Boolean;
Begin
    Result := (Copy(Path, 2, 1) = ':') Or (Copy(Path, 1, 2) = '\\') Or (Copy(Path, 1, 2) = '//');
End;

Function EdJournalLine(Seq : Integer; Stamp : String; Op : String; Body : String) : String;
Var
    T : String;
Begin
    T := Chr(9);
    Result := IntToStr(Seq) + T + EdClean(Stamp) + T + EdClean(Op) + T
        + EdPart(Body, Chr(2), 0) + T + EdPart(Body, Chr(2), 1) + T
        + EdPart(Body, Chr(2), 3) + T + EdPart(Body, Chr(2), 4) + T
        + EdPart(Body, Chr(2), 5) + T + EdPart(Body, Chr(2), 7);
End;

Function EdReplay(Text : String) : String;
Var
    Rest, Line, Op, Path, Key : String;
    P : Integer;
    Done, Sets, Clears : Boolean;
Begin
    Result := '';
    Rest := Text;
    Done := False;
    While (Rest <> '') And (Not Done) Do
    Begin
        P := Pos(Chr(10), Rest);
        If P = 0 Then
        Begin
            Line := Rest;
            Rest := '';
        End
        Else
        Begin
            Line := Copy(Rest, 1, P - 1);
            Rest := Copy(Rest, P + 1, Length(Rest));
        End;
        If Copy(Line, Length(Line), 1) = Chr(13) Then Line := Copy(Line, 1, Length(Line) - 1);
        If Line <> '' Then
        Begin
            Op := EdPart(Line, Chr(9), 2);
            Path := EdPart(Line, Chr(9), 3);
            Key := EdKey(Path);
            Sets := (Op = 'E') Or (Op = 'L');
            Clears := (Op = 'S') Or (Op = 'C') Or (Op = 'R');
            If (EdFieldCount(Line, Chr(9)) <> 9) Or (Key = '') Or Not (Sets Or Clears) Then
                Done := True;
            If (Not Done) And Sets Then
                Result := EdWith(Result, Key, EdBody(Path, EdPart(Line, Chr(9), 4),
                    EdPart(Line, Chr(9), 1), EdPart(Line, Chr(9), 5),
                    EdPart(Line, Chr(9), 6), EdPart(Line, Chr(9), 7), Op,
                    EdPart(Line, Chr(9), 8)));
            If (Not Done) And Clears Then
                Result := EdWithout(Result, Key);
        End;
    End;
End;

Function EdJournalPath(Dummy : Integer) : String;
Begin
    Result := WorkspaceDir + 'eda_ai_edited_journal.txt';
End;

Procedure EdJournal(Op : String; Body : String);
Var
    F : TextFile;
    Path : String;
Begin
    If EdQuiet Then Exit;
    EdSeq := EdSeq + 1;
    Try
        Path := EdJournalPath(0);
        AssignFile(F, Path);
        If FileExists(Path) Then Append(F) Else Rewrite(F);
        Try
            WriteLn(F, EdJournalLine(EdSeq, EdStamp(0), Op, Body));
        Finally
            CloseFile(F);
        End;
    Except
        EdJournalFailed := EdJournalFailed + 1;
    End;
End;

Procedure EdMark(Path : String; Projects : String; Age : Integer; Command : String;
    Session : String; Note : String);
Var
    Key, Body, Stamp : String;
Begin
    Key := EdKey(Path);
    If Key = '' Then Exit;
    Stamp := EdStamp(0);
    Body := EdBodyOf(EdRecord, Key);
    If (Body <> '') And (EdPart(Body, Chr(2), 6) = 'E') Then
    Begin
        If Age <= EdAgeOf(EdPart(Body, Chr(2), 3)) Then
        Begin
            EdRecord := EdWith(EdRecord, Key, EdBody(EdPart(Body, Chr(2), 0),
                EdPart(Body, Chr(2), 1), Stamp, EdPart(Body, Chr(2), 3),
                Command, Session, 'E', EdPart(Body, Chr(2), 7)));
            Exit;
        End;
        { Saved since the first edit, and edited again: a new entry. }
        EdJournal('S', Body);
        If Projects = '' Then Projects := EdPart(Body, Chr(2), 1);
    End;
    Body := EdBody(Path, Projects, Stamp, IntToStr(Age), Command, Session, 'E', Note);
    EdRecord := EdWith(EdRecord, Key, Body);
    EdJournal('E', Body);
End;

Function EdKeyFor(Path : String) : String;
Var
    N, Hits : Integer;
    Key, Name : String;
Begin
    Result := '';
    If Path = '' Then Exit;
    If EdLooksFull(Path) Then
    Begin
        Result := EdKey(Path);
        Exit;
    End;
    Name := UpperCase(ExtractFileName(Path));
    Hits := 0;
    N := 0;
    Key := EdKeyAt(EdRecord, 0);
    While Key <> '' Do
    Begin
        If UpperCase(ExtractFileName(Key)) = Name Then
        Begin
            Inc(Hits);
            Result := Key;
        End;
        Inc(N);
        Key := EdKeyAt(EdRecord, N);
    End;
    If Hits <> 1 Then Result := '';
End;

Procedure EdDropPending(Key : String);
Var
    Rest, Item, Kept : String;
    P : Integer;
Begin
    Kept := '';
    Rest := EdPending;
    P := Pos(Chr(3), Rest);
    While P > 0 Do
    Begin
        Item := Copy(Rest, 1, P);
        Rest := Copy(Rest, P + 1, Length(Rest));
        If EdKey(Copy(Item, 2, Pos(Chr(2), Item) - 2)) <> Key Then Kept := Kept + Item;
        P := Pos(Chr(3), Rest);
    End;
    EdPending := Kept;
End;

Procedure EdForget(Path : String; Op : String);
Var
    Key, Body : String;
Begin
    Key := EdKeyFor(Path);
    If Key = '' Then Exit;
    EdDropPending(Key);
    Body := EdBodyOf(EdRecord, Key);
    If (Body = '') Or (EdPart(Body, Chr(2), 6) <> 'E') Then Exit;
    EdRecord := EdWithout(EdRecord, Key);
    EdJournal(Op, Body);
End;

Function EdIsOpen(Path : String) : Boolean;
Var
    Workspace : IWorkspace;
    Proj : IProject;
    Have : String;
    I : Integer;
Begin
    Result := False;
    If Path = '' Then Exit;
    Try
        If Client.GetDocumentByPath(Path) <> Nil Then Result := True;
    Except
        Result := False;
    End;
    If Result Then Exit;
    Workspace := Nil;
    Try Workspace := GetWorkspace; Except Workspace := Nil; End;
    If Workspace = Nil Then Exit;
    For I := 0 To Workspace.DM_ProjectCount - 1 Do
    Begin
        Proj := Nil;
        Try Proj := Workspace.DM_Projects(I); Except Proj := Nil; End;
        If Proj <> Nil Then
        Begin
            Have := '';
            Try Have := Proj.DM_ProjectFullPath; Except Have := ''; End;
            If EdKey(Have) = EdKey(Path) Then
            Begin
                Result := True;
                Exit;
            End;
        End;
    End;
End;

Procedure EdRefresh(AfterRestart : Integer);
Var
    Snapshot, Key, Body, Path, Reason : String;
    N : Integer;
Begin
    Reason := 'closed without saving';
    If AfterRestart = 1 Then Reason := 'not open when the bridge started again';
    Snapshot := EdRecord;
    N := 0;
    Key := EdKeyAt(Snapshot, 0);
    While Key <> '' Do
    Begin
        Body := EdBodyOf(Snapshot, Key);
        If EdPart(Body, Chr(2), 6) = 'E' Then
        Begin
            Path := EdPart(Body, Chr(2), 0);
            If EdAgeNow(Path) > EdAgeOf(EdPart(Body, Chr(2), 3)) Then
            Begin
                EdRecord := EdWithout(EdRecord, Key);
                EdJournal('S', Body);
            End
            Else
            Begin
                If Not EdIsOpen(Path) Then
                Begin
                    Body := EdBody(Path, EdPart(Body, Chr(2), 1), EdPart(Body, Chr(2), 2),
                        EdPart(Body, Chr(2), 3), EdPart(Body, Chr(2), 4),
                        EdPart(Body, Chr(2), 5), 'L', Reason);
                    EdRecord := EdWith(EdRecord, Key, Body);
                    EdJournal('L', Body);
                End;
            End;
        End;
        Inc(N);
        Key := EdKeyAt(Snapshot, N);
    End;
End;

Procedure PcbBeginEdit(Dummy : Integer);
Begin
    WriteSerial := WriteSerial + 1;
    If PcbEditDepth <= 0 Then
    Begin
        PcbEditDepth := 0;
        PCBServer.PreProcess;
    End;
    PcbEditDepth := PcbEditDepth + 1;
End;

Procedure PcbEndEdit(Dummy : Integer);
Begin
    If PcbEditDepth > 0 Then PcbEditDepth := PcbEditDepth - 1;
    If PcbEditDepth = 0 Then PCBServer.PostProcess;
End;

Procedure NoteWriteFailed(Where : String);
Begin
    Inc(WritesFailed);
    { The first eight places are enough to find the cause; the count says }
    { how many more there were.                                           }
    If WritesFailed <= 8 Then
    Begin
        If WritesFailedAt <> '' Then WritesFailedAt := WritesFailedAt + ',';
        { Labels are code names; a quote is the one character that could  }
        { break the JSON (EscapeJsonString is in a later unit).            }
        WritesFailedAt := WritesFailedAt + '"'
            + StringReplace(StringReplace(Where, '\', '/', MkSet(rfReplaceAll)),
                            '"', '''', MkSet(rfReplaceAll)) + '"';
    End;
End;

Procedure MarkDocDirtyByPath(FilePath : String);
Var
    ServerDoc : IServerDocument;
Begin
    If FilePath = '' Then Exit;
    NoteDocEdited(FilePath);
    ServerDoc := Client.GetDocumentByPath(FilePath);
    If ServerDoc = Nil Then Exit;
    Try ServerDoc.SetModified(True); Except NoteWriteFailed('mark document modified (save may skip it)'); End;
End;

Function DocIsModified(FilePath : String) : Boolean;
Var
    ServerDoc : IServerDocument;
Begin
    Result := False;
    If FilePath = '' Then Exit;
    ServerDoc := Nil;
    Try
        ServerDoc := Client.GetDocumentByPath(FilePath);
        If ServerDoc <> Nil Then
            If ServerDoc.Modified Then Result := True;
    Except
        Result := False;
    End;
End;

Function ProjectBoardPaths(Project : IProject) : String;
Var
    Doc : IDocument;
    Path : String;
    I : Integer;
Begin
    Result := '';
    If Project = Nil Then Exit;
    For I := 0 To Project.DM_LogicalDocumentCount - 1 Do
    Begin
        Doc := Project.DM_LogicalDocuments(I);
        If Doc = Nil Then Continue;
        Path := '';
        Try Path := Doc.DM_FullPath; Except End;
        If Path = '' Then Continue;
        If (UpperCase(Doc.DM_DocumentKind) <> 'PCB') And
           (Pos('.PCBDOC', UpperCase(Path)) <= 0) Then Continue;
        If Result <> '' Then Result := Result + '|';
        Result := Result + Path;
    End;
End;

Function CountBoardPaths(Paths : String) : Integer;
Var
    I : Integer;
Begin
    Result := 0;
    If Paths = '' Then Exit;
    Result := 1;
    For I := 1 To Length(Paths) Do
        If Copy(Paths, I, 1) = '|' Then Inc(Result);
End;

Function ProjectOwningPath(Workspace : IWorkspace; FilePath : String) : IProject;
Var
    Project : IProject;
    Doc : IDocument;
    Path : String;
    I, P : Integer;
Begin
    Result := Nil;
    If (Workspace = Nil) Or (FilePath = '') Then Exit;
    For P := 0 To Workspace.DM_ProjectCount - 1 Do
    Begin
        Project := Workspace.DM_Projects(P);
        If Project = Nil Then Continue;
        For I := 0 To Project.DM_LogicalDocumentCount - 1 Do
        Begin
            Doc := Project.DM_LogicalDocuments(I);
            If Doc = Nil Then Continue;
            Path := '';
            Try Path := Doc.DM_FullPath; Except End;
            If UpperCase(Path) = UpperCase(FilePath) Then
            Begin
                Result := Project;
                Exit;
            End;
        End;
    End;
End;

Function GetPCBBoardAnywhere(Dummy : Integer): IPCB_Board;
Var
    Workspace : IWorkspace;
    Project, Owner : IProject;
    Doc : IDocument;
    ServerDoc : IServerDocument;
    PrevView : IServerDocumentView;
    Path, FocusKind, FocusPath, Candidates, AllBoards, Picked, Scope : String;
    P, Found : Integer;
Begin
    Result := Nil;

    Workspace := GetWorkspace;
    If Workspace = Nil Then Exit;

    { Fast path: a PCB tab is focused, so the PCB editor server is loaded    }
    { and PCBServer.GetCurrentPCBBoard resolves. Gate on the focused doc's   }
    { kind, read through the DM layer (which never loads a server). If no    }
    { PcbDoc has been opened this session the PCB server module is not       }
    { registered, and merely REFERENCING PCBServer.GetCurrentPCBBoard raises }
    { an uncatchable "Undeclared identifier" modal (late-bound against the   }
    { absent server) that Try/Except cannot swallow and that hangs the       }
    { polling loop. So only touch PCBServer when a PCB is actually focused.  }
    Doc := Workspace.DM_FocusedDocument;
    FocusKind := '';
    FocusPath := '';
    If Doc <> Nil Then
    Begin
        Try FocusKind := UpperCase(Doc.DM_DocumentKind); Except End;
        Try FocusPath := Doc.DM_FullPath; Except End;
    End;
    If FocusKind = 'PCB' Then
    Begin
        Result := PCBServer.GetCurrentPCBBoard;
        If Result <> Nil Then Exit;
    End;

    { Pick the board. The owning project first: a schematic or a library   }
    { of a design means that design's board. A library package or the     }
    { script project owns no board, and falls through to the open-wide    }
    { rule.                                                                }
    Picked := '';
    Scope := '';
    Owner := ProjectOwningPath(Workspace, FocusPath);
    Candidates := ProjectBoardPaths(Owner);
    Found := CountBoardPaths(Candidates);
    If Found = 1 Then
        Picked := Candidates
    Else If Found > 1 Then
        Scope := 'its project ' + ExtractFileName(Owner.DM_ProjectFullPath)
            + ' holds ' + IntToStr(Found) + ' boards'
    Else
    Begin
        AllBoards := '';
        For P := 0 To Workspace.DM_ProjectCount - 1 Do
        Begin
            Project := Workspace.DM_Projects(P);
            Candidates := ProjectBoardPaths(Project);
            If Candidates = '' Then Continue;
            If AllBoards <> '' Then AllBoards := AllBoards + '|';
            AllBoards := AllBoards + Candidates;
        End;
        Candidates := AllBoards;
        Found := CountBoardPaths(Candidates);
        If Found = 1 Then
            Picked := Candidates
        Else If Found > 1 Then
            Scope := IntToStr(Found) + ' boards are open across the projects';
    End;

    If Picked = '' Then
    Begin
        If Found > 1 Then
        Begin
            If FocusKind = '' Then FocusKind := 'no document';
            BoardMissWhy := 'No board is in front (' + FocusKind + ') and '
                + Scope + ' ('
                + StringReplace(Candidates, '|', ', ', MkSet(rfReplaceAll))
                + '), so no board was picked. Focus the board first'
                + ' (pcb_focus_board), or pass its path where the tool takes one.';
            If FocusKind = 'PCBLIB' Then
                BoardMissWhy := BoardMissWhy + ' For the library use the lib_ tools.';
        End;
        Exit;
    End;

    { Open the picked board. Opening loads the PCB server and moves focus   }
    { to it; a non-nil ServerDoc from OpenDocument('PCB', ...) proves the   }
    { server is now registered, so the GetCurrentPCBBoard read below is     }
    { safe. The IPCB_Board pointer stays valid after we restore the user's  }
    { previous view.                                                        }
    PrevView := Nil;
    Try
        If (Client <> Nil) Then PrevView := Client.GetCurrentView;
    Except End;

    Path := Picked;
    ServerDoc := Nil;
    Try ServerDoc := Client.OpenDocument('PCB', Path); Except End;
    If ServerDoc <> Nil Then
    Begin
        Try Client.ShowDocument(ServerDoc); Except End;
        Try Result := PCBServer.GetCurrentPCBBoard; Except End;
        If Result <> Nil Then
        Begin
            BoardFallbackPath := Path;
            BoardFallbackFrom := FocusKind;
        End;
    End;

    { Restore the user's prior view so the focus blink is invisible. }
    If (PrevView <> Nil) And (Client <> Nil) Then
        Try Client.ShowDocument(PrevView.OwnerDocument); Except End;
End;

Function ResolvePCBBoard(Path : String) : IPCB_Board;
Var
    ServerDoc : IServerDocument;
    Workspace : IWorkspace;
    Project : IProject;
    Doc : IDocument;
    DocPath : String;
    I, P : Integer;
    InProject : Boolean;
Begin
    Result := Nil;
    If Path = '' Then
    Begin
        Result := GetPCBBoardAnywhere(0);
        Exit;
    End;
    ServerDoc := Nil;
    Try ServerDoc := Client.GetDocumentByPath(Path); Except ServerDoc := Nil; End;
    If ServerDoc = Nil Then
    Begin
        InProject := False;
        Try Workspace := GetWorkspace; Except Workspace := Nil; End;
        If Workspace <> Nil Then
            For P := 0 To Workspace.DM_ProjectCount - 1 Do
            Begin
                Project := Workspace.DM_Projects(P);
                If Project = Nil Then Continue;
                For I := 0 To Project.DM_LogicalDocumentCount - 1 Do
                Begin
                    Doc := Project.DM_LogicalDocuments(I);
                    If Doc = Nil Then Continue;
                    DocPath := '';
                    Try DocPath := Doc.DM_FullPath; Except End;
                    If UpperCase(DocPath) = UpperCase(Path) Then InProject := True;
                End;
            End;
        { A file in no project opens as a free document, which it is   }
        { anyway (a scratch copy); a path naming no file is refused.   }
        If Not InProject Then
            If Not FileExists(Path) Then Exit;
        Try ServerDoc := Client.OpenDocument('PCB', Path); Except ServerDoc := Nil; End;
        If ServerDoc = Nil Then Exit;
    End;
    Try Client.ShowDocument(ServerDoc); Except End;
    Try Result := PCBServer.GetCurrentPCBBoard; Except Result := Nil; End;
    If Result <> Nil Then
        If UpperCase(Result.FileName) <> UpperCase(Path) Then Result := Nil;
End;

Function FrontPCBBoardPath(Dummy : Integer) : String;
Var
    Board : IPCB_Board;
Begin
    Result := '';
    Try Board := PCBServer.GetCurrentPCBBoard; Except Board := Nil; End;
    If Board <> Nil Then
        Try Result := Board.FileName; Except Result := ''; End;
End;

Function GetPCBBoardForMutation(Var Why : String) : IPCB_Board;
Var
    Workspace : IWorkspace;
    Project : IProject;
    Doc : IDocument;
    Path, Candidates, OnePath : String;
    I, P, Found : Integer;
Begin
    Result := Nil;
    Why := '';

    Workspace := GetWorkspace;
    If Workspace = Nil Then
    Begin
        Why := 'No workspace is open.';
        Exit;
    End;

    { A focused PcbDoc is unambiguous, whatever else is open. }
    Doc := Workspace.DM_FocusedDocument;
    If (Doc <> Nil) And (UpperCase(Doc.DM_DocumentKind) = 'PCB') Then
    Begin
        Result := PCBServer.GetCurrentPCBBoard;
        If Result <> Nil Then Exit;
    End;

    Found := 0;
    Candidates := '';
    OnePath := '';
    For P := 0 To Workspace.DM_ProjectCount - 1 Do
    Begin
        Project := Workspace.DM_Projects(P);
        If Project = Nil Then Continue;
        For I := 0 To Project.DM_LogicalDocumentCount - 1 Do
        Begin
            Doc := Project.DM_LogicalDocuments(I);
            If Doc = Nil Then Continue;
            Path := '';
            Try Path := Doc.DM_FullPath; Except End;
            If Path = '' Then Continue;
            If (UpperCase(Doc.DM_DocumentKind) <> 'PCB') And
               (Pos('.PCBDOC', UpperCase(Path)) <= 0) Then Continue;
            Found := Found + 1;
            OnePath := Path;
            If Candidates <> '' Then Candidates := Candidates + ', ';
            Candidates := Candidates + Path;
        End;
    End;

    If Found = 0 Then
    Begin
        Why := 'No PCB document is open, so there is nothing to edit.';
        Exit;
    End;

    If Found > 1 Then
    Begin
        Why := 'This edits a board, and ' + IntToStr(Found)
            + ' are open with none of them focused: ' + Candidates
            + '. Refusing rather than picking one. Focus the board you '
            + 'mean, or name it with board_path. A library being in front '
            + 'does NOT make this edit apply to the library.';
        Exit;
    End;

    { Exactly one board open. Opening it is safe because there is no other }
    { one it could have meant.                                             }
    Result := ResolvePCBBoard(OnePath);
    If Result = Nil Then
        Why := 'The only open board, ' + OnePath + ', could not be opened.';
End;

Function SaveHeldBack(Path : String) : Boolean;
Var
    Name : String;
Begin
    Result := SavingOff;
    If Not Result Then Exit;
    SavesHeld := SavesHeld + 1;
    Name := ExtractFileName(Path);
    If (Name <> '') And (Pos('|' + Name + '|', '|' + HeldFiles + '|') = 0) Then
    Begin
        If HeldFiles <> '' Then HeldFiles := HeldFiles + '|';
        HeldFiles := HeldFiles + Name;
    End;
End;

Function LoadTextFile(SL : TStringList; FilePath : String) : Boolean;
Var
    Stream : THandleStream;
    Attempt : Integer;
    Handle : Integer;
    Ok : Boolean;
Begin
    { Read every file through here, never SL.LoadFromFile. A sharing          }
    { violation inside LoadFromFile's TFileStream arrived as a modal          }
    { EFOpenError on Altium Designer 26.10.1.5 before the surrounding         }
    { Try/Except ran, stalling the polling loop. FileOpen returns -1 on a     }
    { sharing violation instead of raising, and once the handle is held       }
    { LoadFromStream has no open left to fail. The lock is usually brief (a   }
    { scanner touching a freshly written file), so retry for about 180 ms.    }
    { False when the file is missing or stayed locked; SL is then empty.      }
    Ok := False;
    SL.Text := '';
    If FileExists(FilePath) Then
    Begin
        Attempt := 0;
        While Attempt < 12 Do
        Begin
            Inc(Attempt);
            Handle := FileOpen(FilePath, fmOpenRead Or fmShareDenyNone);
            If Handle <> -1 Then
            Begin
                Try
                    Stream := THandleStream.Create(Handle);
                    Try
                        Try
                            SL.LoadFromStream(Stream);
                            Ok := True;
                        Except
                            Ok := False;
                        End;
                    Finally
                        Stream.Free;
                    End;
                Finally
                    FileClose(Handle);
                End;
            End;
            If Ok Then Break;
            Sleep(15);
        End;
    End;
    Result := Ok;
End;

Function ProjectMemberNames(Project : IProject) : String;
Var
    J : Integer;
    Doc : IDocument;
    Entry, Names : String;
Begin
    Names := '|';
    If Project <> Nil Then
        For J := 0 To Project.DM_LogicalDocumentCount - 1 Do
        Begin
            Doc := Project.DM_LogicalDocuments(J);
            If Doc = Nil Then Continue;
            Entry := '';
            Try Entry := Doc.DM_FullPath; Except End;
            If (Entry = '') Or (Not FileExists(Entry)) Then Continue;
            Entry := UpperCase(ExtractFileName(Entry));
            If Pos('|' + Entry + '|', Names) = 0 Then Names := Names + Entry + '|';
        End;
    Result := Names;
End;

Function ProjectListedNames(Project : IProject) : String;
Var
    Path, Key, Rec, Names, Rest : String;
    P, Age : Integer;
    Store : TStringList;
Begin
    Names := '';
    Path := '';
    If Project <> Nil Then Try Path := Project.DM_ProjectFullPath; Except End;
    If (Path <> '') And FileExists(Path) Then
    Begin
        If ProjectListedRead <> 'yes' Then
        Begin
            ProjectListedRead := 'yes';
            ProjectListed := '';
            Store := TStringList.Create;
            Try
                If (WorkspaceDir <> '') And LoadTextFile(Store, WorkspaceDir + PROJECT_LISTED_FILE) Then
                    ProjectListed := Store.Text;
            Finally
                Store.Free;
            End;
        End;
        Age := -1;
        Try Age := FileAge(Path); Except Age := -1; End;
        Key := Chr(1) + UpperCase(Path) + Chr(2);
        P := Pos(Key, ProjectListed);
        If P > 0 Then
        Begin
            Rest := Copy(ProjectListed, P + Length(Key), Length(ProjectListed));
            Rec := Copy(Rest, 1, Pos(Chr(3), Rest) - 1);
            If Copy(Rec, 1, Pos(Chr(2), Rec) - 1) = IntToStr(Age) Then
                Names := Copy(Rec, Pos(Chr(2), Rec) + 1, Length(Rec))
            Else
            Begin
                ProjectListed := Copy(ProjectListed, 1, P - 1)
                    + Copy(Rest, Length(Rec) + 2, Length(Rest));
                P := 0;
            End;
        End;
        If P = 0 Then
        Begin
            Names := ProjectMemberNames(Project);
            If Length(ProjectListed) > 200000 Then ProjectListed := '';
            ProjectListed := ProjectListed + Key + IntToStr(Age) + Chr(2) + Names + Chr(3);
            If WorkspaceDir <> '' Then
            Begin
                Store := TStringList.Create;
                Try
                    Store.Text := ProjectListed;
                    Try Store.SaveToFile(WorkspaceDir + PROJECT_LISTED_FILE); Except { kept in memory } End;
                Finally
                    Store.Free;
                End;
            End;
        End;
    End;
    Result := Names;
End;

Function ProjectFileNeedsSave(Project : IProject) : Boolean;
Var
    ProjDoc : IServerDocument;
    Path, Listed, Names, One : String;
    Needs : Boolean;
Begin
    Result := False;
    If Project = Nil Then Exit;
    Path := '';
    Try Path := Project.DM_ProjectFullPath; Except End;
    If (Path = '') Or (Not FileExists(Path)) Then Exit;
    ProjDoc := Nil;
    Try ProjDoc := Client.GetDocumentByPath(Path); Except End;
    If ProjDoc = Nil Then Exit;
    Needs := False;
    Try Needs := ProjDoc.Modified; Except End;
    If Not Needs Then
    Begin
        Listed := ProjectListedNames(Project);
        Names := ProjectMemberNames(Project);
        Names := Copy(Names, 2, Length(Names));
        While Names <> '' Do
        Begin
            One := Copy(Names, 1, Pos('|', Names) - 1);
            Names := Copy(Names, Pos('|', Names) + 1, Length(Names));
            If (One <> '') And (Pos('|' + One + '|', Listed) = 0) Then Needs := True;
        End;
    End;
    Result := Needs;
End;

Function CountDirtyInProject(Project : IProject) : Integer;
Var
    J : Integer;
    Doc : IDocument;
    ServerDoc : IServerDocument;
Begin
    Result := 0;
    If Project = Nil Then Exit;
    For J := 0 To Project.DM_LogicalDocumentCount - 1 Do
    Begin
        Doc := Project.DM_LogicalDocuments(J);
        If Doc <> Nil Then
        Begin
            Try
                ServerDoc := Client.GetDocumentByPath(Doc.DM_FullPath);
                If (ServerDoc <> Nil) And ServerDoc.Modified Then
                    Result := Result + 1;
            Except End;
        End;
    End;
    { The project file counts too: a still_dirty of 0 that missed it left }
    { a project naming a file no longer on disk (#291).                   }
    If ProjectFileNeedsSave(Project) Then Result := Result + 1;
End;

Function CountDirtyDocuments(Dummy : Integer): Integer;
Var
    Workspace : IWorkspace;
    I : Integer;
Begin
    Result := 0;
    Workspace := GetWorkspace;
    If Workspace = Nil Then Exit;
    For I := 0 To Workspace.DM_ProjectCount - 1 Do
        Result := Result + CountDirtyInProject(Workspace.DM_Projects(I));
    Try
        Result := Result + CountDirtyInProject(Workspace.DM_FreeDocumentsProject);
    Except End;
End;

Function LooksAbsolutePath(P : String) : Boolean;
Begin
    Result := (Copy(P, 2, 1) = ':') Or (Copy(P, 1, 2) = '\\');
End;

Function DistinctPathsAdd(List : String; P : String) : String;
Begin
    Result := List;
    If P = '' Then Exit;
    If Pos('|' + UpperCase(P) + '|', '|' + UpperCase(List) + '|') > 0 Then Exit;
    If Result = '' Then
        Result := P
    Else
        Result := Result + '|' + P;
End;

Function OnlyDistinctPath(List : String) : String;
Begin
    Result := '';
    If (List <> '') And (Pos('|', List) = 0) Then Result := List;
End;

Function DocServerPath(Doc : IDocument) : String;
Var
    ServerDoc : IServerDocument;
    P : String;
Begin
    Result := '';
    If Doc = Nil Then Exit;
    ServerDoc := Nil;
    Try ServerDoc := Doc.DM_ServerDocument; Except ServerDoc := Nil; End;
    If ServerDoc = Nil Then Exit;
    P := '';
    Try P := ServerDoc.FileName; Except P := ''; End;
    If LooksAbsolutePath(P) Then Result := P;
End;

Function DocPathsNamedIn(Project : IProject; Wanted : String; Found : String) : String;
Var
    J : Integer;
    Doc : IDocument;
    Full : String;
Begin
    Result := Found;
    If Project = Nil Then Exit;
    For J := 0 To Project.DM_LogicalDocumentCount - 1 Do
    Begin
        Doc := Project.DM_LogicalDocuments(J);
        If Doc <> Nil Then
        Begin
            Full := '';
            Try Full := Doc.DM_FullPath; Except End;
            If (Full <> '') And (Not LooksAbsolutePath(Full))
                And (UpperCase(ExtractFileName(Full)) = UpperCase(Wanted)) Then
                Full := DocServerPath(Doc);
            If LooksAbsolutePath(Full)
                And (UpperCase(ExtractFileName(Full)) = UpperCase(Wanted)) Then
                Result := DistinctPathsAdd(Result, Full);
        End;
    End;
End;

Function ResolveLoadedDocPath(NameOrPath : String) : String;
Var
    Workspace : IWorkspace;
    Wanted, Found : String;
    I : Integer;
Begin
    Result := '';
    If NameOrPath = '' Then Exit;
    If LooksAbsolutePath(NameOrPath) Then
    Begin
        Result := NameOrPath;
        Exit;
    End;

    Wanted := ExtractFileName(NameOrPath);
    Workspace := GetWorkspace;
    If Workspace = Nil Then Exit;

    Found := '';
    For I := 0 To Workspace.DM_ProjectCount - 1 Do
        Found := DocPathsNamedIn(Workspace.DM_Projects(I), Wanted, Found);
    Try
        Found := DocPathsNamedIn(Workspace.DM_FreeDocumentsProject, Wanted, Found);
    Except End;
    Result := OnlyDistinctPath(Found);
End;

Function DocFullPath(Doc : IDocument) : String;
Var
    P, Own, Resolved : String;
Begin
    Result := '';
    If Doc = Nil Then Exit;
    P := '';
    Try P := Doc.DM_FullPath; Except P := ''; End;
    If LooksAbsolutePath(P) Then
    Begin
        Result := P;
        Exit;
    End;
    Own := DocServerPath(Doc);
    If Own <> '' Then
    Begin
        Result := Own;
        Exit;
    End;
    If P <> '' Then
    Begin
        Result := P;
        Exit;
    End;
    Try P := Doc.DM_FileName; Except P := ''; End;
    If (P <> '') And (Not LooksAbsolutePath(P)) Then
    Begin
        Resolved := ResolveLoadedDocPath(P);
        If Resolved <> '' Then P := Resolved;
    End;
    Result := P;
End;

Function ResolveDefaultWorkspaceDir(Dummy : Integer) : String;
Begin
    Result := 'C:\ProgramData\eda-ai-agent\workspace\';
End;

Function ReadFileContent(FilePath : String) : String;
Var
    SL : TStringList;
    Content : String;
Begin
    { NOTE: stash the content in a LOCAL string and assign Result from it as }
    { the LAST statement. Assigning Result directly from SL.Text (an object  }
    { property) and then Exit-ing triggers the DelphiScript return-clobber    }
    { bug: the caller receives the FilePath argument instead of the file      }
    { content, so the dispatcher reads the request path as the command and    }
    { silently processes nothing. See delphiscript_result_clobber.            }
    Content := '';
    SL := TStringList.Create;
    Try
        If LoadTextFile(SL, FilePath) Then Content := SL.Text;
    Finally
        SL.Free;
    End;
    Result := Content;
End;

Procedure WriteFileContent(FilePath : String; Content : String);
Var
    SL : TStringList;
    Attempt : Integer;
    Ok : Boolean;
Begin
    { Write via TStringList.SaveToFile, NOT TextFile Rewrite/Write. Rewrite    }
    { raises a low-level EInOutError on a sharing violation (I/O error 32)     }
    { that the Altium script engine surfaces as a modal before the            }
    { surrounding Try/Except can swallow it, stalling the polling loop.        }
    { SaveToFile goes through a TFileStream and raises an ordinary VCL         }
    { exception that Try/Except catches cleanly -- no engine modal. The lock   }
    { is transient (Defender scan, or Python reading the response mid-write),  }
    { so retry briefly. Same idiom as the proven sibling MCP                  }
    { (OutputLines.Text := json; SaveToFile).                                 }
    { CLEAR THE DESTINATION FIRST, with calls that cannot raise.

      MEASURED: EFCreateError, "Cannot create file ... because it is
      being used by another process", arrived as a modal and stalled the
      polling loop. The retry below cannot help with that, because the
      engine surfaces the exception before the surrounding Try/Except
      runs, so the first failure is already a modal. Same behaviour that
      defeated Try/Except around StrToFloat, same answer: stop the
      exception happening rather than trying to catch it.

      FileExists and DeleteFile return Booleans and do not raise, so this
      loop is safe no matter who holds the file. Only once the name is
      free is the raising create attempted.

      tmp + RenameFile would be the tidier fix and is ruled out: the
      sibling implementation in reference/CoAltium records that
      DelphiScript's RenameFile silently failed for some paths and the
      response never reached its final filename.

      This does not make a create infallible. A fresh name can still be
      grabbed between the check and the create, by a virus scanner most
      likely. It removes the reported case, which is a create against a
      name that is already there and already held. }
    Attempt := 0;
    While (Attempt < 40) And FileExists(FilePath) Do
    Begin
        Inc(Attempt);
        DeleteFile(FilePath);
        If FileExists(FilePath) Then Sleep(15);
    End;

    Attempt := 0;
    While Attempt < 12 Do
    Begin
        Inc(Attempt);
        Ok := False;
        SL := TStringList.Create;
        Try
            Try
                SL.Text := Content;
                SL.SaveToFile(FilePath);
                Ok := True;
            Except
                Ok := False;
            End;
        Finally
            SL.Free;
        End;
        If Ok Then Exit;
        { The destination may have reappeared, so clear it again before
          the next create rather than repeating the failing call. }
        If FileExists(FilePath) Then DeleteFile(FilePath);
        Sleep(15);
    End;
End;

Procedure AppendLog(Line : String);
Var
    F : TextFile;
    LogPath : String;
Begin
    Try
        LogPath := WorkspaceDir + 'eda_ai_activity.log';
        AssignFile(F, LogPath);
        If FileExists(LogPath) Then Append(F) Else Rewrite(F);
        Try
            WriteLn(F, Line);
        Finally
            CloseFile(F);
        End;
    Except
        // Never raise from the logger
    End;
End;

Function FormatLogStamp(Dummy : Integer): String;
Begin
    Try
        Result := FormatDateTime('yyyy-mm-dd hh:nn:ss.zzz', Now);
    Except
        Result := '';
    End;
End;

Function HexDigitValue(Ch : String) : Integer;
Var
    O : Integer;
Begin
    Result := -1;
    If Length(Ch) <> 1 Then Exit;
    O := Ord(Ch[1]);
    If (O >= Ord('0')) And (O <= Ord('9')) Then Result := O - Ord('0')
    Else If (O >= Ord('a')) And (O <= Ord('f')) Then Result := O - Ord('a') + 10
    Else If (O >= Ord('A')) And (O <= Ord('F')) Then Result := O - Ord('A') + 10;
End;

Function UnescapeJsonString(S : String) : String;
Var
    I, L : Integer;
    Ch, NextCh, HexStr : String;
    Code, D0, D1, D2, D3 : Integer;
Begin
    // Char-by-char JSON unescape with full \uXXXX support. The naive
    // StringReplace cascade (\t -> tab, \n -> LF, ..., \\ -> \) is broken
    // for sequences like \\temp, handles escapes left-to-right so \\
    // collapses to \ before evaluating the following char.
    Result := '';
    I := 1;
    L := Length(S);
    While I <= L Do
    Begin
        Ch := Copy(S, I, 1);
        If (Ch = '\') And (I < L) Then
        Begin
            NextCh := Copy(S, I + 1, 1);
            If NextCh = '\' Then Begin Result := Result + '\'; Inc(I, 2); End
            Else If NextCh = 'n' Then Begin Result := Result + #10; Inc(I, 2); End
            Else If NextCh = 't' Then Begin Result := Result + #9; Inc(I, 2); End
            Else If NextCh = 'r' Then Begin Result := Result + #13; Inc(I, 2); End
            Else If NextCh = '"' Then Begin Result := Result + '"'; Inc(I, 2); End
            Else If NextCh = '/' Then Begin Result := Result + '/'; Inc(I, 2); End
            Else If NextCh = 'b' Then Begin Result := Result + #8; Inc(I, 2); End
            Else If NextCh = 'f' Then Begin Result := Result + #12; Inc(I, 2); End
            Else If NextCh = 'u' Then
            Begin
                // \uXXXX, 4 hex digits. Codepoints <= 255 become one
                // character; higher ones are replaced with '?'. The bridge
                // sends non-ASCII as literal UTF-8 behind a byte-order mark
                // (_publish_request), so only control characters arrive
                // escaped from it.
                If I + 5 <= L Then
                Begin
                    HexStr := Copy(S, I + 2, 4);
                    D0 := HexDigitValue(Copy(HexStr, 1, 1));
                    D1 := HexDigitValue(Copy(HexStr, 2, 1));
                    D2 := HexDigitValue(Copy(HexStr, 3, 1));
                    D3 := HexDigitValue(Copy(HexStr, 4, 1));
                    If (D0 >= 0) And (D1 >= 0) And (D2 >= 0) And (D3 >= 0) Then
                    Begin
                        Code := (D0 * 4096) + (D1 * 256) + (D2 * 16) + D3;
                        If Code <= 255 Then
                            Result := Result + Chr(Code)
                        Else
                            Result := Result + '?';
                        Inc(I, 6);
                    End
                    Else
                    Begin
                        // Bad hex, keep literal
                        Result := Result + Ch + NextCh;
                        Inc(I, 2);
                    End;
                End
                Else
                Begin
                    Result := Result + Ch + NextCh;
                    Inc(I, 2);
                End;
            End
            Else
            Begin
                // Unknown escape, keep both chars literally
                Result := Result + Ch + NextCh;
                Inc(I, 2);
            End;
        End
        Else
        Begin
            Result := Result + Ch;
            Inc(I);
        End;
    End;
End;

Function CanonicalPathValue(Key : String; Value : String) : String;
Var
    K : String;
Begin
    Result := Value;
    K := LowerCase(Key);
    If Not ((Copy(K, Length(K) - 3, 4) = 'path')
        Or (Copy(K, Length(K) - 6, 7) = 'library')
        Or (Copy(K, Length(K) - 4, 5) = '_file')
        Or (K = 'destination')) Then Exit;
    If (Length(Value) >= 3) And (Copy(Value, 2, 1) = ':')
        And ((Copy(Value, 3, 1) = '/') Or (Copy(Value, 3, 1) = '\')) Then
        Result := StringReplace(Value, '/', '\', -1)
    Else If (Copy(Value, 1, 2) = '//') Or (Copy(Value, 1, 2) = '\\') Then
        Result := StringReplace(Value, '/', '\', -1);
End;

Function JsonBuildIndex(Json : String) : String;
Var
    I, N, Depth, StrStart, ValStart, LastNonWs : Integer;
    Ch, Key, Keys : String;
    InStr, ExpectKey, InValue : Boolean;
Begin
    Keys := '|';
    N := Length(Json);
    Depth := 0;
    InStr := False;
    ExpectKey := False;
    InValue := False;
    Key := '';
    StrStart := 0;
    ValStart := 0;
    LastNonWs := 0;
    I := 1;
    While I <= N Do
    Begin
        Ch := Copy(Json, I, 1);
        If InStr Then
        Begin
            If Ch = '\' Then
                I := I + 1
            Else If Ch = '"' Then
            Begin
                InStr := False;
                LastNonWs := I;
                If (Depth = 1) And ExpectKey Then
                Begin
                    Key := Copy(Json, StrStart + 1, I - StrStart - 1);
                    ExpectKey := False;
                End;
            End;
        End
        Else If (Ch <> ' ') And (Ch <> #9) And (Ch <> #10) And (Ch <> #13) Then
        Begin
            If InValue And (ValStart = 0) Then ValStart := I;
            If Ch = '"' Then
            Begin
                InStr := True;
                StrStart := I;
            End
            Else If (Ch = '{') Or (Ch = '[') Then
            Begin
                Inc(Depth);
                If (Depth = 1) And (Ch = '{') Then ExpectKey := True;
                LastNonWs := I;
            End
            Else If (Depth = 1) And (Ch = ':') And (Key <> '') And (Not InValue) Then
            Begin
                InValue := True;
                ValStart := 0;
            End
            Else If (Depth = 1) And ((Ch = ',') Or (Ch = '}')) Then
            Begin
                If InValue And (ValStart > 0) And (Pos('|', Key) = 0)
                    And (Pos('=', Key) = 0)
                    And (Pos('|' + Key + '=', Keys) = 0) Then
                    Keys := Keys + Key + '=' + IntToStr(ValStart) + ','
                        + IntToStr(LastNonWs) + '|';
                InValue := False;
                Key := '';
                If Ch = ',' Then
                    ExpectKey := True
                Else
                    Break;
            End
            Else If (Ch = '}') Or (Ch = ']') Then
            Begin
                Dec(Depth);
                LastNonWs := I;
            End
            Else
                LastNonWs := I;
        End;
        I := I + 1;
    End;
    Result := Keys;
End;

Function JsonIndexOf(Json : String) : String;
Var
    Keys : String;
Begin
    If Json = JsonIdxDoc0 Then Keys := JsonIdx0
    Else If Json = JsonIdxDoc1 Then Keys := JsonIdx1
    Else If Json = JsonIdxDoc2 Then Keys := JsonIdx2
    Else If Json = JsonIdxDoc3 Then Keys := JsonIdx3
    Else
    Begin
        Keys := JsonBuildIndex(Json);
        If JsonIdxNext = 1 Then
        Begin
            JsonIdxDoc1 := Json;
            JsonIdx1 := Keys;
        End
        Else If JsonIdxNext = 2 Then
        Begin
            JsonIdxDoc2 := Json;
            JsonIdx2 := Keys;
        End
        Else If JsonIdxNext = 3 Then
        Begin
            JsonIdxDoc3 := Json;
            JsonIdx3 := Keys;
        End
        Else
        Begin
            JsonIdxDoc0 := Json;
            JsonIdx0 := Keys;
        End;
        If JsonIdxNext >= 3 Then JsonIdxNext := 0 Else JsonIdxNext := JsonIdxNext + 1;
    End;
    Result := Keys;
End;

Function ExtractJsonValue(Json : String; Key : String) : String;
Var
    Keys, Span, Value : String;
    P, S, E : Integer;
Begin
    Result := '';
    If (Key = '') Or (Pos('"' + Key + '"', Json) = 0) Then Exit;
    Keys := JsonIndexOf(Json);
    P := Pos('|' + Key + '=', Keys);
    If P = 0 Then
    Begin
        { The name is in the text but not as a top-level key: nested, or a
          string value. Logged once per key, so a caller that meant a
          nested value shows up in activity.log. }
        If Pos('|' + Key + '|', JsonNestedSeen) = 0 Then
        Begin
            JsonNestedSeen := JsonNestedSeen + '|' + Key + '|';
            AppendLog(FormatLogStamp(0) + ',0,_json_key_not_top_level,' + Key);
        End;
        Exit;
    End;
    Span := Copy(Keys, P + Length(Key) + 2, Length(Keys));
    Span := Copy(Span, 1, Pos('|', Span) - 1);
    S := StrToIntDef(Copy(Span, 1, Pos(',', Span) - 1), 0);
    E := StrToIntDef(Copy(Span, Pos(',', Span) + 1, Length(Span)), 0);
    If (S <= 0) Or (E < S) Then Exit;
    If Copy(Json, S, 1) = '"' Then
        Value := CanonicalPathValue(Key, UnescapeJsonString(Copy(Json, S + 1, E - S - 1)))
    Else
        Value := Copy(Json, S, E - S + 1);
    Result := Value;
End;

Function BuildSuccessResponse(RequestId : String; Data : String) : String;
Begin
    If Data = '' Then
        Data := 'null';
    Result := '{"protocol_version":' + IntToStr(PROTOCOL_VERSION) +
              ',"id":"' + RequestId + '","success":true,"data":' +
              Data + ',"error":null}';
End;

Function MessageNamesATool(Msg : String) : Boolean;
Begin
    Result := (Pos('pcb_', Msg) > 0) Or (Pos('lib_', Msg) > 0)
           Or (Pos('sch_', Msg) > 0) Or (Pos('proj_', Msg) > 0)
           Or (Pos('obj_', Msg) > 0) Or (Pos('app_', Msg) > 0)
           Or (Pos('run_', Msg) > 0);
End;

Function FocusedDocumentNote(Dummy : Integer) : String;
Var
    Workspace : IWorkspace;
    Doc : IDocument;
    Name : String;
Begin
    Result := '';
    Try
        Workspace := GetWorkspace;
        If Workspace = Nil Then Exit;
        Doc := Workspace.DM_FocusedDocument;
        If Doc = Nil Then
        Begin
            Result := 'No document has editor focus.';
            Exit;
        End;
        Name := ExtractFileName(Doc.DM_FullPath);
        If Name <> '' Then
            Result := 'The focused document is ' + Name + ' ('
                    + Doc.DM_DocumentKind + ').';
    Except
        Result := '';
    End;
End;

Function WithFullStop(S : String) : String;
Var
    Last : String;
Begin
    Result := S;
    If S = '' Then Exit;
    Last := Copy(S, Length(S), 1);
    If (Last <> '.') And (Last <> '!') And (Last <> '?') Then
        Result := S + '.';
End;

Function CrossDocumentHint(ErrorCode : String) : String;
Begin
    Result := '';
    If (ErrorCode = 'NO_PCBLIB') Then
        Result := 'This is the LIBRARY tool and needs a .PcbLib. The same '
                + 'operation on an open board is in the pcb_ namespace.'
    Else If (ErrorCode = 'NO_SCHLIB') Then
        Result := 'This is the LIBRARY tool and needs a .SchLib. For a '
                + 'sheet, the sch_ and obj_ tools act on the open .SchDoc.'
    Else If (ErrorCode = 'NO_PCB') Or (ErrorCode = 'NO_BOARD') Then
        Result := 'This tool acts on an open .PcbDoc. To edit a footprint '
                + 'inside a .PcbLib, use the lib_ tools instead.'
    Else If (ErrorCode = 'NO_SCHDOC') Or (ErrorCode = 'NO_SCHEMATIC') Then
        Result := 'This tool acts on an open .SchDoc sheet. To edit a '
                + 'symbol inside a .SchLib, use the lib_ tools instead.';
End;

Function BuildErrorResponseDetailed(RequestId : String; ErrorCode : String;
                                    ErrorMsg : String; DetailsJson : String) : String;
Var
    EscMsg, Ch, HexDigits, Hint, Focus : String;
    I, O : Integer;
    Pointed : Boolean;
Begin
    { The generic hint goes on only when the handler has not already    }
    { pointed somewhere itself: a specific pointer beats the generic one }
    { and must not be doubled. Decided on the handler's own words,       }
    { BEFORE the focus note is added, because a file name such as        }
    { power_lib_parts.SchLib contains "lib_" and would read as a pointer.}
    { Why GetPCBBoardAnywhere gave no board, when it decided not to guess. }
    If (ErrorCode = 'NO_PCB') And (BoardMissWhy <> '') Then
        ErrorMsg := WithFullStop(ErrorMsg) + ' ' + BoardMissWhy;
    Hint := CrossDocumentHint(ErrorCode);
    Pointed := MessageNamesATool(ErrorMsg);
    If Hint <> '' Then
    Begin
        { A fact, not a pointer, so it goes on every wrong-document refusal. }
        Focus := FocusedDocumentNote(0);
        If Focus <> '' Then
            ErrorMsg := WithFullStop(ErrorMsg) + ' ' + Focus;
        If Not Pointed Then
            ErrorMsg := WithFullStop(ErrorMsg) + ' ' + Hint;
    End;

    // Inline escape (EscapeJsonString is not yet declared in build order).
    // Must also \uXXXX-escape control and non-ASCII characters: one raw
    // byte >127 in an error message (an accented file path, say) makes the
    // whole response unparseable on the Python side and hides the real
    // error. All four digits: a CJK path is above 255.
    HexDigits := '0123456789abcdef';
    EscMsg := '';
    For I := 1 To Length(ErrorMsg) Do
    Begin
        Ch := Copy(ErrorMsg, I, 1);
        O := Ord(Ch[1]);
        If O = Ord('\') Then EscMsg := EscMsg + '\\'
        Else If O = Ord('"') Then EscMsg := EscMsg + '\"'
        Else If O = 13 Then EscMsg := EscMsg + '\r'
        Else If O = 10 Then EscMsg := EscMsg + '\n'
        Else If O = 9 Then EscMsg := EscMsg + '\t'
        Else If (O < 32) Or (O >= 128) Then
            EscMsg := EscMsg + '\u'
                + Copy(HexDigits, ((O Shr 12) And $F) + 1, 1)
                + Copy(HexDigits, ((O Shr 8) And $F) + 1, 1)
                + Copy(HexDigits, ((O Shr 4) And $F) + 1, 1)
                + Copy(HexDigits, (O And $F) + 1, 1)
        Else
            EscMsg := EscMsg + Ch;
    End;
    If DetailsJson = '' Then
        Result := '{"protocol_version":' + IntToStr(PROTOCOL_VERSION) +
                  ',"id":"' + RequestId + '","success":false,"data":null,' +
                  '"error":{"code":"' + ErrorCode + '","message":"' + EscMsg +
                  '","details":null}}'
    Else
        Result := '{"protocol_version":' + IntToStr(PROTOCOL_VERSION) +
                  ',"id":"' + RequestId + '","success":false,"data":null,' +
                  '"error":{"code":"' + ErrorCode + '","message":"' + EscMsg +
                  '","details":' + DetailsJson + '}}';

    { The message as written, for the status window. Read back out of the
      JSON it loses every character above 255 to '?', since the unescaper
      cannot build one in this script host (issue #91). }
    LastErrorId := RequestId;
    LastErrorCode := ErrorCode;
    LastErrorMsg := ErrorMsg;
End;

Function BuildErrorResponse(RequestId : String; ErrorCode : String; ErrorMsg : String) : String;
Begin
    Result := BuildErrorResponseDetailed(RequestId, ErrorCode, ErrorMsg, '');
End;

Procedure EnsureWorkspaceDir(Dummy : Integer);
Begin
    If WorkspaceDir = '' Then
        WorkspaceDir := ResolveDefaultWorkspaceDir(0);
    If Not DirectoryExists(WorkspaceDir) Then
        ForceDirectories(WorkspaceDir);
End;

Function SavingOffError(RequestId : String; What : String) : String;
Begin
    Result := BuildErrorResponse(RequestId, 'SAVING_OFF',
        What + ' Saving is switched off on the bridge dashboard, so nothing '
        + 'was written. Turn the Saving switch back on there to save.');
End;

Procedure LoadSavingSwitch(Dummy : Integer);
Var
    Content : String;
Begin
    SavingOff := False;
    If Not FileExists(WorkspaceDir + SAVING_FILE) Then Exit;
    Content := ReadFileContent(WorkspaceDir + SAVING_FILE);
    SavingOff := LowerCase(ExtractJsonValue(Content, 'saving')) = 'off';
End;

Function IsValidRequestId(Id : String) : Boolean;
Var
    I, O : Integer;
    Ch : String;
Begin
    Result := False;
    If (Length(Id) < 1) Or (Length(Id) > 64) Then Exit;
    For I := 1 To Length(Id) Do
    Begin
        Ch := Copy(Id, I, 1);
        O := Ord(Ch[1]);
        If Not (((O >= Ord('0')) And (O <= Ord('9'))) Or
                ((O >= Ord('a')) And (O <= Ord('z'))) Or
                ((O >= Ord('A')) And (O <= Ord('Z'))) Or
                (Ch = '-') Or (Ch = '_')) Then
            Exit;
    End;
    Result := True;
End;

Function ResponseFilePath(RequestId : String) : String;
Begin
    Result := WorkspaceDir + 'eda_ai_response_' + RequestId + '.json';
End;

Function ProgressFilePath(RequestId : String) : String;
Begin
    Result := WorkspaceDir + 'eda_ai_progress_' + RequestId + '.json';
End;

Procedure StartProgress(RequestId : String);
Var
    ProgressPath : String;
Begin
    If Not IsValidRequestId(RequestId) Then Exit;
    ProgressPath := ProgressFilePath(RequestId);
    Try
        WriteFileContent(ProgressPath,
            '{"started_ms":' + IntToStr(GetTickCount) + '}');
    Except End;
End;

Procedure EndProgress(RequestId : String);
Var ProgressPath : String;
Begin
    If Not IsValidRequestId(RequestId) Then Exit;
    ProgressPath := ProgressFilePath(RequestId);
    Try DeleteFile(ProgressPath); Except End;
End;

Procedure WriteResponseFile(RequestId : String; JsonContent : String);
Var
    FinalPath : String;
Begin
    If Not IsValidRequestId(RequestId) Then Exit;
    FinalPath := ResponseFilePath(RequestId);
    WriteFileContent(FinalPath, JsonContent);
End;
