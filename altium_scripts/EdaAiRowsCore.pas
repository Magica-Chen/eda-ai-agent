{ SPDX-License-Identifier: Apache-2.0 }
{ Copyright (c) 2026 George Saliba <george.saliba@salitronic.com>       }
{ Copyright (c) 2026 Vincent Himpe <vincent.himpe@gmail.com>            }
{ Modified by eda-ai-agent contributors for the Altium-only bridge. }

Function RowsIntStr(S : String) : Boolean;
Var
    D : String;
    I : Integer;
Begin
    Result := False;
    D := S;
    If Copy(D, 1, 1) = '-' Then D := Copy(D, 2, Length(D));
    If (D = '') Or (Length(D) > 10) Then Exit;
    If (Length(D) > 1) And (Copy(D, 1, 1) = '0') Then Exit;
    If (D = '0') And (Copy(S, 1, 1) = '-') Then Exit;
    For I := 1 To Length(D) Do
        If (D[I] < '0') Or (D[I] > '9') Then Exit;
    { same length: text order is number order. The 32-bit bound is TEXT    }
    { here, spelled in two parts: the bridge keeps the literal out of its  }
    { units (AD 25 rejects it as a number; see MAX_INT in EdaAiMain.pas).       }
    If (Length(D) = 10) And (D > ('214748364' + '7')) Then Exit;
    Result := True;
End;

Function RowsLen(Coord : Double; Units : String) : String;
Begin
    Result := IntToStr(Round(Coord));
End;

Function RowsCoord(Value : String; Units : String) : Integer;
Begin
    If RowsIntStr(Trim(Value)) Then Result := StrToInt(Trim(Value)) Else Result := 0;
End;

Function RowsAngle(Value : Double) : String;
Begin
    Result := IntToStr(Round(Value * 10000.0));
End;

Function RowsAngleDeg(Value : String) : Double;
Begin
    If RowsIntStr(Trim(Value)) Then Result := StrToInt(Trim(Value)) / 10000.0
    Else Result := 0;
End;

Function RowsIntOr(Value : String; Fallback : Integer) : Integer;
Begin
    If RowsIntStr(Trim(Value)) Then Result := StrToInt(Trim(Value)) Else Result := Fallback;
End;

Function RowsIntOf(Value : String) : Integer;
Begin
    If RowsIntStr(Trim(Value)) Then Result := StrToInt(Trim(Value)) Else Result := 0;
End;

Procedure RowsProfStart(Params : String);
Begin
    RowsProfOn := Trim(ExtractJsonValue(Params, 'profile')) = '1';
    RowsProfText := '';
    RowsProfTick := GetTickCount;
    RowsProfStartTick := RowsProfTick;
End;

Procedure RowsProfMark(Stage : String);
Var
    T : Integer;
Begin
    If Not RowsProfOn Then Exit;
    T := GetTickCount;
    RowsProfText := RowsProfText + ',"' + Stage + '":' + IntToStr(T - RowsProfTick);
    RowsProfTick := T;
End;

Function RowsProfJson(Dummy : Integer) : String;
Begin
    Result := '';
    If Not RowsProfOn Then Exit;
    Result := ',"profile":{"total":' + IntToStr(GetTickCount - RowsProfStartTick)
        + RowsProfText + '}';
End;

Function RowsFieldAt(Spec : String; Name : String) : Integer;
Begin
    Result := Pos('|' + LowerCase(Trim(Name)) + ':', '|' + Spec);
End;

Function RowsFieldType(Spec : String; Name : String) : String;
Var
    P : Integer;
    N : String;
Begin
    Result := '';
    N := LowerCase(Trim(Name));
    P := RowsFieldAt(Spec, N);
    If P = 0 Then Exit;
    Result := Copy('|' + Spec, P + Length(N) + 2, 1);
End;

Function RowsFieldWritable(Spec : String; Name : String) : Boolean;
Var
    P : Integer;
    N : String;
Begin
    Result := False;
    N := LowerCase(Trim(Name));
    P := RowsFieldAt(Spec, N);
    If P = 0 Then Exit;
    Result := Copy('|' + Spec, P + Length(N) + 4, 1) = 'w';
End;

Function RowsSpecNames(Spec : String) : TStringList;
Var
    Rest, Item : String;
    P : Integer;
Begin
    Result := TStringList.Create;
    Rest := Spec;
    While Rest <> '' Do
    Begin
        P := Pos('|', Rest);
        If P = 0 Then
        Begin
            Item := Rest;
            Rest := '';
        End
        Else
        Begin
            Item := Copy(Rest, 1, P - 1);
            Rest := Copy(Rest, P + 1, Length(Rest));
        End;
        P := Pos(':', Item);
        If P > 0 Then Item := Copy(Item, 1, P - 1);
        Item := LowerCase(Trim(Item));
        If Item <> '' Then Result.Add(Item);
    End;
End;

Function RowsSpecNameList(Spec : String) : String;
Var
    Names : TStringList;
    I : Integer;
Begin
    Result := '';
    Names := RowsSpecNames(Spec);
    Try
        For I := 0 To Names.Count - 1 Do
        Begin
            If Result <> '' Then Result := Result + ', ';
            Result := Result + Names.Strings[I];
        End;
    Finally
        Names.Free;
    End;
End;

Function RowsParseFields(Spec : String; Wanted : String; Var Problem : String) : TStringList;
Var
    Rest, Item : String;
    P : Integer;
    All : TStringList;
Begin
    Problem := '';
    Result := TStringList.Create;
    Result.Add('id');
    If Trim(Wanted) = '' Then
    Begin
        All := RowsSpecNames(Spec);
        Try
            For P := 0 To All.Count - 1 Do
                If All.Strings[P] <> 'id' Then Result.Add(All.Strings[P]);
        Finally
            All.Free;
        End;
        Exit;
    End;
    Rest := Wanted;
    While Rest <> '' Do
    Begin
        P := Pos(',', Rest);
        If P = 0 Then
        Begin
            Item := Rest;
            Rest := '';
        End
        Else
        Begin
            Item := Copy(Rest, 1, P - 1);
            Rest := Copy(Rest, P + 1, Length(Rest));
        End;
        Item := LowerCase(Trim(Item));
        If Item = '' Then Continue;
        If RowsFieldType(Spec, Item) = '' Then
        Begin
            Problem := 'unknown field "' + Item + '"; this kind has: '
                + RowsSpecNameList(Spec);
            Exit;
        End;
        If Result.IndexOf(Item) < 0 Then Result.Add(Item);
    End;
End;

Function RowsFieldTypes(Spec : String; Fields : TStringList) : TStringList;
Var
    I : Integer;
Begin
    Result := TStringList.Create;
    For I := 0 To Fields.Count - 1 Do
        Result.Add(RowsFieldType(Spec, Fields.Strings[I]));
End;

Function RowsPointListOk(Text : String) : Boolean;
Var
    Rest, Pt : String;
    I, N : Integer;
Begin
    Result := False;
    Rest := Trim(Text);
    N := 0;
    While Rest <> '' Do
    Begin
        I := Pos(';', Rest);
        If I > 0 Then
        Begin
            Pt := Trim(Copy(Rest, 1, I - 1));
            Rest := Trim(Copy(Rest, I + 1, Length(Rest)));
        End
        Else
        Begin
            Pt := Trim(Rest);
            Rest := '';
        End;
        I := Pos(',', Pt);
        If I < 1 Then Exit;
        If Not RowsIntStr(Trim(Copy(Pt, 1, I - 1))) Then Exit;
        If Not RowsIntStr(Trim(Copy(Pt, I + 1, Length(Pt)))) Then Exit;
        Inc(N);
    End;
    Result := N >= 2;
End;

Function RowsOutlineOk(Text : String) : Boolean;
Var
    Rest, Pt, A, B, C : String;
    I, N : Integer;
Begin
    Result := False;
    Rest := Trim(Text);
    N := 0;
    While Rest <> '' Do
    Begin
        I := Pos(';', Rest);
        If I > 0 Then
        Begin
            Pt := Trim(Copy(Rest, 1, I - 1));
            Rest := Trim(Copy(Rest, I + 1, Length(Rest)));
        End
        Else
        Begin
            Pt := Trim(Rest);
            Rest := '';
        End;
        I := Pos(',', Pt);
        If I < 1 Then Exit;
        A := Trim(Copy(Pt, 1, I - 1));
        B := Trim(Copy(Pt, I + 1, Length(Pt)));
        C := '';
        I := Pos(',', B);
        If I > 0 Then
        Begin
            C := Trim(Copy(B, I + 1, Length(B)));
            B := Trim(Copy(B, 1, I - 1));
        End;
        If Not RowsIntStr(A) Then Exit;
        If Not RowsIntStr(B) Then Exit;
        If C <> '' Then
        Begin
            If Not RowsIntStr(C) Then Exit;
            If Length(C) > 8 Then Exit;
            If Abs(StrToInt(C)) >= 3600000 Then Exit;
        End;
        Inc(N);
    End;
    Result := N >= 3;
End;

Function RowsTypeWord(T : String) : String;
Begin
    If T = 'l' Then Result := 'a length in 1/10000 mil'
    Else If T = 'a' Then Result := 'an angle in 1/10000 degree'
    Else If T = 'v' Then Result := 'points x,y;x,y in 1/10000 mil'
    Else If T = 'o' Then Result := 'x,y;x,y,sweep in 1/10000 mil and 1/10000 degree'
    Else Result := 'an integer';
End;

Function RowsTypeProblem(T : String; Name : String; Value : String) : String;
Var
    V : String;
Begin
    Result := '';
    V := Trim(Value);
    If ((T = 'l') Or (T = 'a') Or (T = 'i')) And (Not RowsIntStr(V)) Then
        Result := Name + ' takes a whole number (' + RowsTypeWord(T)
            + '; no decimals, no leading zeros), not "' + Value + '"'
    Else If (T = 'b') And (LowerCase(V) <> 'true') And (LowerCase(V) <> 'false') Then
        Result := Name + ' takes true or false, not "' + Value + '"'
    Else If (T = 'v') And (Not RowsPointListOk(V)) Then
        Result := Name + ' takes two or more points, x,y;x,y (' + RowsTypeWord(T)
            + ', whole numbers), not "' + Value + '"'
    Else If (T = 'o') And (Not RowsOutlineOk(V)) Then
        Result := Name + ' takes three or more vertices, ' + RowsTypeWord(T)
            + ' (whole numbers, a sweep under a full turn), not "' + Value + '"';
End;

Function RowsValueProblem(Spec : String; Name : String; Value : String) : String;
Begin
    Result := RowsTypeProblem(RowsFieldType(Spec, Name), Name, Value);
End;

Function RowsCompileWhere(Spec : String; Where : String; Var Problem : String) : TStringList;
Var
    Rest, Cond, Name, Op, Value : String;
    P : Integer;
Begin
    Problem := '';
    Result := TStringList.Create;
    Rest := Where;
    While Rest <> '' Do
    Begin
        P := Pos('`', Rest);
        If P = 0 Then
        Begin
            Cond := Rest;
            Rest := '';
        End
        Else
        Begin
            Cond := Copy(Rest, 1, P - 1);
            Rest := Copy(Rest, P + 1, Length(Rest));
        End;
        If Trim(Cond) = '' Then Continue;
        P := FilterOpPos(Cond);
        Op := FilterOpText(Cond);
        If (P = 0) Or (Op = '') Then
        Begin
            Problem := '"' + Cond + '" is not field op value (op = != < > <= >= ~ !~)';
            Exit;
        End;
        Name := LowerCase(Trim(Copy(Cond, 1, P - 1)));
        Value := Trim(Copy(Cond, P + Length(Op), Length(Cond)));
        If RowsFieldType(Spec, Name) = '' Then
        Begin
            Problem := 'unknown field "' + Name + '" in where; this kind has: '
                + RowsSpecNameList(Spec);
            Exit;
        End;
        If (Op <> '~') And (Op <> '!~') Then
        Begin
            Problem := RowsValueProblem(Spec, Name, Value);
            If Problem <> '' Then
            Begin
                Problem := 'where: ' + Problem;
                Exit;
            End;
        End;
        Result.Add(Name + Chr(9) + Op + Chr(9) + Value + Chr(9) + RowsFieldType(Spec, Name));
    End;
End;

Function RowsPart(Entry : String; N : Integer) : String;
Var
    Rest : String;
    I, P : Integer;
Begin
    Rest := Entry;
    For I := 1 To N Do
    Begin
        P := Pos(Chr(9), Rest);
        If P = 0 Then
        Begin
            Result := '';
            Exit;
        End;
        Rest := Copy(Rest, P + 1, Length(Rest));
    End;
    P := Pos(Chr(9), Rest);
    If P = 0 Then Result := Rest Else Result := Copy(Rest, 1, P - 1);
End;

Function RowsColumn(Conds : TStringList; N : Integer) : TStringList;
Var
    I : Integer;
Begin
    Result := TStringList.Create;
    For I := 0 To Conds.Count - 1 Do
        Result.Add(RowsPart(Conds.Strings[I], N) + Chr(1));
End;

Function RowsCol(Col : TStringList; I : Integer) : String;
Var
    S : String;
Begin
    S := Col.Strings[I];
    Result := Copy(S, 1, Length(S) - 1);
End;

Function RowsCondHolds(FieldType : String; Have : String; Op : String; Want : String) : Boolean;
Var
    Eq : Boolean;
Begin
    Result := False;
    If Have = '' Then Exit;
    If (FieldType = 'l') Or (FieldType = 'a') Or (FieldType = 'i') Then
    Begin
        { canonical integers on both sides (RowsIntStr at the parse, IntToStr }
        { from the getters): = is text equality, no conversion at all.       }
        If (Op = '~') Or (Op = '!~') Then
        Begin
            Result := FilterOpHolds(Op, Have, Want, False);
            Exit;
        End;
        Want := Trim(Want);
        If Op = '=' Then Result := Have = Want
        Else If Op = '!=' Then Result := Have <> Want
        Else If RowsIntStr(Have) And RowsIntStr(Want) Then
        Begin
            If Op = '<' Then Result := StrToInt(Have) < StrToInt(Want)
            Else If Op = '>' Then Result := StrToInt(Have) > StrToInt(Want)
            Else If Op = '<=' Then Result := StrToInt(Have) <= StrToInt(Want)
            Else If Op = '>=' Then Result := StrToInt(Have) >= StrToInt(Want);
        End;
        Exit;
    End;
    Eq := UpperCase(Have) = UpperCase(Trim(Want));
    Result := FilterOpHolds(Op, Have, Want, Eq);
End;

Function RowsCell(FieldType : String; Value : String) : String;
Begin
    If (FieldType = 's') Or (FieldType = 'v') Or (FieldType = 'o') Then
        Result := '"' + EscapeJsonString(Value) + '"'
    Else If Value = '' Then
        Result := 'null'
    Else If FieldType = 'b' Then
    Begin
        If LowerCase(Value) = 'true' Then Result := 'true' Else Result := 'false';
    End
    Else
        Result := Value;
End;

Function RowsCellCache(N : Integer) : TStringList;
Var
    I : Integer;
Begin
    Result := TStringList.Create;
    For I := 1 To 2 * N Do Result.Add(Chr(1));
End;

Function RowsCellCached(FieldType : String; Value : String; I : Integer;
    Cache : TStringList) : String;
Begin
    If FieldType <> 's' Then
    Begin
        Result := RowsCell(FieldType, Value);
        Exit;
    End;
    If Cache.Strings[2 * I] = Value Then
    Begin
        Result := Cache.Strings[2 * I + 1];
        Exit;
    End;
    Result := RowsCell(FieldType, Value);
    Cache.Strings[2 * I] := Value;
    Cache.Strings[2 * I + 1] := Result;
End;

Function RowsFieldsJson(Fields : TStringList) : String;
Var
    I : Integer;
Begin
    Result := '';
    For I := 0 To Fields.Count - 1 Do
    Begin
        If Result <> '' Then Result := Result + ',';
        Result := Result + '"' + Fields.Strings[I] + '"';
    End;
    Result := '[' + Result + ']';
End;

Function RowsJoin(Lines : TStringList) : String;
Begin
    Result := '';
    If Lines.Count = 0 Then Exit;
    Result := StringReplace(Lines.Text, Chr(13) + Chr(10), ',', -1);
    If Copy(Result, Length(Result), 1) = ',' Then
        Result := Copy(Result, 1, Length(Result) - 1);
End;

Function RowsReadReply(Doc : String; Kind : String; Units : String; Fields : TStringList;
    Lines : TStringList; Offset : Integer; More : Boolean; Scanned : Integer;
    Note : String) : String;
Var
    Joined : String;
Begin
    RowsProfMark('walk');
    Joined := RowsJoin(Lines);
    RowsProfMark('reply');
    Result := '{"doc":"' + Doc + '","kind":"' + Kind + '"'
        + ',"units":"coord"'
        + ',"fields":' + RowsFieldsJson(Fields)
        + ',"rows":[' + Joined + ']'
        + ',"count":' + IntToStr(Lines.Count)
        + ',"offset":' + IntToStr(Offset)
        + ',"more":' + BoolToJsonStr(More)
        + ',"scanned":' + IntToStr(Scanned)
        + ',"note":"' + EscapeJsonString(Note) + '"'
        + RowsProfJson(0) + '}';
End;

Function RowsSplit(Text : String; Sep : String) : TStringList;
Var
    T : String;
    I : Integer;
    Breaks : Boolean;
Begin
    Result := TStringList.Create;
    If Text = '' Then Exit;
    Breaks := (Pos(Chr(13), Text) > 0) Or (Pos(Chr(10), Text) > 0);
    T := Text;
    If Breaks Then
    Begin
        T := StringReplace(T, Chr(13), Chr(16), -1);
        T := StringReplace(T, Chr(10), Chr(17), -1);
    End;
    { A trailing separator would otherwise lose the empty piece after it. }
    Result.Text := StringReplace(T, Sep, Chr(13) + Chr(10), -1) + Chr(13) + Chr(10);
    If Breaks Then
        For I := 0 To Result.Count - 1 Do
            Result.Strings[I] := StringReplace(StringReplace(Result.Strings[I],
                Chr(16), Chr(13), -1), Chr(17), Chr(10), -1);
End;

Function RowsJsonValue(Json : String; Key : String) : String;
Var
    Keys, Span, Raw : String;
    P, S, E : Integer;
Begin
    Result := '';
    If (Key = '') Or (Pos('"' + Key + '"', Json) = 0) Then Exit;
    Keys := JsonIndexOf(Json);
    P := Pos('|' + Key + '=', Keys);
    If P = 0 Then
    Begin
        Result := ExtractJsonValue(Json, Key);
        Exit;
    End;
    Span := Copy(Keys, P + Length(Key) + 2, Length(Keys));
    Span := Copy(Span, 1, Pos('|', Span) - 1);
    S := StrToIntDef(Copy(Span, 1, Pos(',', Span) - 1), 0);
    E := StrToIntDef(Copy(Span, Pos(',', Span) + 1, Length(Span)), 0);
    If (S <= 0) Or (E < S) Or (Copy(Json, S, 1) <> '"') Then
    Begin
        Result := ExtractJsonValue(Json, Key);
        Exit;
    End;
    Raw := Copy(Json, S + 1, E - S - 1);
    If Pos('\', Raw) = 0 Then Result := Raw
    Else Result := UnescapeJsonString(Raw);
End;

Function RowsRowsText(Params : String) : String;
Var
    Name : String;
    SL : TStringList;
Begin
    Name := Trim(RowsJsonValue(Params, 'rows_file'));
    If Name = '' Then
    Begin
        Result := RowsJsonValue(Params, 'rows');
        Exit;
    End;
    If (Pos('\', Name) > 0) Or (Pos('/', Name) > 0) Or (Pos(':', Name) > 0)
        Or (Pos('..', Name) > 0) Then
    Begin
        Result := Chr(1) + 'rows_file is a file name in the bridge workspace, not a path: "'
            + Name + '"';
        Exit;
    End;
    SL := TStringList.Create;
    Try
        If LoadTextFile(SL, WorkspaceDir + Name) Then
            Result := SL.Text
        Else
            Result := Chr(1) + 'rows_file "' + Name
                + '" could not be read from the bridge workspace';
    Finally
        SL.Free;
    End;
End;

Function RowsFlatAdd(Row : String; Keys : TStringList; Vals : TStringList;
    Types : TStringList) : Integer;
Var
    Rest, Field, Key, Value : String;
    P, Q : Integer;
Begin
    Result := Keys.Count;
    Rest := Row;
    While Rest <> '' Do
    Begin
        P := Pos('`', Rest);
        If P = 0 Then
        Begin
            Field := Rest;
            Rest := '';
        End
        Else
        Begin
            Field := Copy(Rest, 1, P - 1);
            Rest := Copy(Rest, P + 1, Length(Rest));
        End;
        If Trim(Field) = '' Then Continue;
        Q := Pos('=', Field);
        If Q = 0 Then
        Begin
            Key := LowerCase(Trim(Field));
            Value := '';
        End
        Else
        Begin
            Key := LowerCase(Trim(Copy(Field, 1, Q - 1)));
            Value := Trim(Copy(Field, Q + 1, Length(Field)));
        End;
        Keys.Add(Key);
        Vals.Add(Value);
        Types.Add(Value);
    End;
End;

Function RowsFlatValue(Keys : TStringList; Vals : TStringList; S : Integer;
    E : Integer; Key : String) : String;
Var
    F : Integer;
Begin
    Result := '';
    For F := S To E - 1 Do
        If Keys.Strings[F] = Key Then Result := Vals.Strings[F];
End;

Function RowsFlatWrites(Keys : TStringList; F : Integer) : Boolean;
Var
    K : String;
Begin
    K := Keys.Strings[F];
    Result := (K <> 'id') And (Copy(K, 1, 1) <> '?');
End;

Function RowsParseFlat(Spec : String; RowsStr : String; Required : String;
    Ids : TStringList; Texts : TStringList; RS : TStringList; RE : TStringList;
    Keys : TStringList; Vals : TStringList; Types : TStringList;
    Var Code : String) : String;
Var
    Row, Id, Key, Name, Value, T, Info : String;
    Order, Plain, OS, OE, AllRows, InfoNames, InfoVals : TStringList;
    I, K, R, S, E, F, Writes, N : Integer;
Begin
    Result := '';
    Code := '';
    Ids.Sorted := True;
    Order := TStringList.Create;
    Plain := TStringList.Create;
    OS := TStringList.Create;
    OE := TStringList.Create;
    { Each field name's type and access, looked up in the table ONCE: a     }
    { write's rows repeat the same few names (stage profile, 2026-11-11).   }
    InfoNames := TStringList.Create;
    InfoVals := TStringList.Create;
    If Copy(RowsStr, 1, 1) = Chr(1) Then
    Begin
        { RowsRowsText could not hand over the rows (see there). }
        Code := 'BAD_ROWS';
        Result := Copy(RowsStr, 2, Length(RowsStr)) + '; nothing was changed';
        AllRows := TStringList.Create;
    End
    Else
        AllRows := RowsSplit(RowsStr, '~~');
    Try
        If Result <> '' Then Exit;
        For R := 0 To AllRows.Count - 1 Do
        Begin
            Row := AllRows.Strings[R];
            If Row = '' Then Continue;
            S := RowsFlatAdd(Row, Keys, Vals, Types);
            E := Keys.Count;
            Id := RowsFlatValue(Keys, Vals, S, E, 'id');
            If (Id = '') Or (Ids.IndexOf(Id) >= 0) Then
            Begin
                Code := 'BAD_ROWS';
                Result := 'every row needs an id of its own (missing or repeated: "'
                    + Id + '"); nothing was changed';
                Exit;
            End;
            Ids.Add(Id);
            Order.Add(Id);
            Plain.Add(Row);
            OS.Add(IntToStr(S));
            OE.Add(IntToStr(E));
            Writes := 0;
            For F := S To E - 1 Do
            Begin
                Key := Keys.Strings[F];
                Value := Vals.Strings[F];
                If Key = 'id' Then
                Begin
                    Types.Strings[F] := 's';
                    Continue;
                End;
                If Copy(Key, 1, 1) = '?' Then Name := Copy(Key, 2, Length(Key))
                Else Name := Key;
                N := InfoNames.IndexOf(Name);
                If N < 0 Then
                Begin
                    Info := RowsFieldType(Spec, Name);
                    If RowsFieldWritable(Spec, Name) Then Info := Info + 'w'
                    Else Info := Info + 'r';
                    InfoNames.Add(Name);
                    InfoVals.Add(Info);
                    N := InfoNames.Count - 1;
                End;
                Info := InfoVals.Strings[N];
                T := Copy(Info, 1, 1);
                If T = 'w' Then T := '';     { not in the table: 'w' / 'r' alone }
                If T = 'r' Then T := '';
                Types.Strings[F] := T;
                If T = '' Then
                Begin
                    Code := 'BAD_FIELD';
                    Result := 'row ' + Id + ': unknown field "' + Name
                        + '"; this kind has: ' + RowsSpecNameList(Spec)
                        + '; nothing was changed';
                    Exit;
                End;
                If Copy(Key, 1, 1) <> '?' Then
                Begin
                    If Copy(Info, Length(Info), 1) <> 'w' Then
                    Begin
                        Code := 'READ_ONLY_FIELD';
                        Result := 'row ' + Id + ': ' + Name + ' is read-only (use ?'
                            + Name + '= to guard on it); nothing was changed';
                        Exit;
                    End;
                    Inc(Writes);
                End;
                If (Value <> '') Or (T <> 's') Then
                Begin
                    Result := RowsTypeProblem(T, Name, Value);
                    If Result <> '' Then
                    Begin
                        Code := 'BAD_VALUE';
                        Result := 'row ' + Id + ': ' + Result + '; nothing was changed';
                        Exit;
                    End;
                End;
            End;
            If Writes = 0 Then
            Begin
                Code := 'BAD_ROWS';
                Result := 'row ' + Id + ' writes nothing; nothing was changed';
                Exit;
            End;
            If (Required <> '')
                And (RowsFlatValue(Keys, Vals, S, E, '?' + LowerCase(Required)) = '') Then
            Begin
                Code := 'BAD_ROWS';
                Result := 'row ' + Id + ' needs ?' + Required + '= (where the object is); '
                    + 'nothing was changed';
                Exit;
            End;
        End;
        If Ids.Count = 0 Then
        Begin
            Code := 'MISSING_PARAMS';
            Result := 'rows is empty';
            Exit;
        End;
        { A placeholder per id (an empty Add is refused by the linter), each }
        { then replaced by its row.                                          }
        For I := 0 To Ids.Count - 1 Do
        Begin
            Texts.Add('-');
            RS.Add('0');
            RE.Add('0');
        End;
        For I := 0 To Order.Count - 1 Do
        Begin
            K := Ids.IndexOf(Order.Strings[I]);
            Texts.Strings[K] := Plain.Strings[I];
            RS.Strings[K] := OS.Strings[I];
            RE.Strings[K] := OE.Strings[I];
        End;
    Finally
        Order.Free;
        Plain.Free;
        OS.Free;
        OE.Free;
        InfoNames.Free;
        InfoVals.Free;
        AllRows.Free;
    End;
End;

Function RowsTableCut(Var T : String) : String;
Var
    M : String;
    P : Integer;
Begin
    M := Chr(13) + Chr(10) + Chr(1) + Chr(13) + Chr(10);
    P := Pos(M, T);
    If P = 0 Then
    Begin
        Result := T;
        T := '';
        Exit;
    End;
    { the line break that ends the section's last line stays with it, so an }
    { empty last line is kept                                               }
    Result := Copy(T, 1, P + 1);
    T := Copy(T, P + 5, Length(T));
End;

Function RowsDigitLines(Text : String) : Boolean;
Var
    X : String;
    I : Integer;
Begin
    Result := False;
    If (Text = '') Or (Pos(Chr(13) + Chr(10) + Chr(13) + Chr(10), Chr(13) + Chr(10) + Text) > 0) Then
        Exit;
    X := Text;
    For I := 0 To 9 Do
        X := StringReplace(X, IntToStr(I), '', -1);
    If StringReplace(X, Chr(13) + Chr(10), '', -1) <> '' Then Exit;
    { no line of ten digits or more }
    X := Chr(13) + Chr(10) + Text;
    For I := 0 To 9 Do
        X := StringReplace(X, IntToStr(I), '0', -1);
    Result := Pos('0000000000', X) = 0;
End;

Function RowsTableTake(Spec : String; Text : String; Ids : TStringList; Texts : TStringList;
    RS : TStringList; RE : TStringList; Keys : TStringList; Vals : TStringList;
    Types : TStringList; Var Code : String) : String;
Var
    T, Head, Sec, KT, Key, Name, FT, CRLF : String;
    H, Fields, Order, S0, E0 : TStringList;
    N, M, I, K : Integer;
    Last : String;
Begin
    Result := '';
    Code := 'BAD_ROWS';
    CRLF := Chr(13) + Chr(10);
    T := Text;
    If Copy(T, Length(T) - 1, 2) <> CRLF Then T := T + CRLF;
    H := TStringList.Create;
    Fields := TStringList.Create;
    Order := TStringList.Create;
    S0 := TStringList.Create;
    E0 := TStringList.Create;
    Try
        Head := RowsTableCut(T);
        H.Text := Head;
        If (H.Count <> 4) Or (H.Strings[0] <> 'ROWSTABLE 1')
            Or (Not RowsDigitLines(H.Strings[1] + CRLF + H.Strings[2])) Then
        Begin
            Result := 'the rows table file is not one rows.py wrote; nothing was changed';
            Exit;
        End;
        N := StrToInt(H.Strings[1]);
        M := StrToInt(H.Strings[2]);
        Fields.Text := RowsTableCut(T);
        Order.Text := RowsTableCut(T);
        Sec := RowsTableCut(T);
        If Not RowsDigitLines(Sec) Then
        Begin
            Result := 'the rows table''s row starts are not whole numbers; nothing was changed';
            Exit;
        End;
        S0.Text := Sec;
        Sec := RowsTableCut(T);
        If Not RowsDigitLines(Sec) Then
        Begin
            Result := 'the rows table''s row ends are not whole numbers; nothing was changed';
            Exit;
        End;
        E0.Text := Sec;
        Sec := RowsTableCut(T);
        Keys.Text := Sec;
        Vals.Text := T;
        If (N < 1) Or (Order.Count <> N) Or (S0.Count <> N) Or (E0.Count <> N)
            Or (Keys.Count <> M) Or (Vals.Count <> M) Then
        Begin
            Result := 'the rows table does not hold the ' + IntToStr(N) + ' rows and '
                + IntToStr(M) + ' cells it says; nothing was changed';
            Exit;
        End;
        If H.Strings[3] = '1' Then
            For I := 0 To M - 1 Do
                Vals.Strings[I] := StringReplace(StringReplace(Vals.Strings[I],
                    Chr(16), Chr(13), -1), Chr(17), Chr(10), -1);

        { Each distinct key once against the kind's table; the cell types by }
        { replacing each key's line with its type letter (native calls). Two }
        { equal keys are never neighbours: a row starts with its id and holds }
        { a key once (rows.py).                                              }
        KT := CRLF + Sec;
        For I := 0 To Fields.Count - 1 Do
        Begin
            Key := Fields.Strings[I];
            If Key = 'id' Then FT := 's'
            Else
            Begin
                If Copy(Key, 1, 1) = '?' Then Name := Copy(Key, 2, Length(Key))
                Else Name := Key;
                FT := RowsFieldType(Spec, Name);
                If FT = '' Then
                Begin
                    Code := 'BAD_FIELD';
                    Result := 'unknown field "' + Name + '"; this kind has: '
                        + RowsSpecNameList(Spec) + '; nothing was changed';
                    Exit;
                End;
                If (Copy(Key, 1, 1) <> '?') And (Not RowsFieldWritable(Spec, Name)) Then
                Begin
                    Code := 'READ_ONLY_FIELD';
                    Result := Name + ' is read-only (use ?' + Name
                        + '= to guard on it); nothing was changed';
                    Exit;
                End;
            End;
            KT := StringReplace(KT, CRLF + Key + CRLF, CRLF + Chr(2) + FT + CRLF, -1);
        End;
        { every line replaced: Chr(2) + a letter, M times, then the last break; }
        { a line left (a key not in the list) keeps its break and its text.    }
        Sec := StringReplace(KT, CRLF + Chr(2), Chr(2), -1);
        If Length(Sec) <> 2 * M + 2 Then
        Begin
            Result := 'the rows table has keys its key list does not name; nothing was changed';
            Exit;
        End;
        Types.Text := StringReplace(Copy(KT, 3, Length(KT)), Chr(2), '', -1);

        { Ids sorted (binary IndexOf); a repeated id is dropped by the sorted }
        { list, so the count tells.                                          }
        Ids.Sorted := True;
        Ids.Text := Order.Text;
        If Ids.Count <> N Then
        Begin
            Result := 'every row needs an id of its own (one is repeated); nothing was changed';
            Exit;
        End;
        Texts.Text := Ids.Text;
        RS.Text := Ids.Text;
        RE.Text := Ids.Text;
        Last := '0';
        For I := 0 To N - 1 Do
        Begin
            { the rows one after another, from cell 0 to cell M }
            If S0.Strings[I] <> Last Then
            Begin
                Result := 'the rows table''s rows are not one after another; nothing was changed';
                Exit;
            End;
            Last := E0.Strings[I];
            K := Ids.IndexOf(Order.Strings[I]);
            RS.Strings[K] := S0.Strings[I];
            RE.Strings[K] := Last;
        End;
        If Last <> IntToStr(M) Then
        Begin
            Result := 'the rows table''s rows do not end at its last cell; nothing was changed';
            Exit;
        End;
        Code := '';
    Finally
        H.Free;
        Fields.Free;
        Order.Free;
        S0.Free;
        E0.Free;
    End;
End;

Function RowsUndoOff(Params : String) : Boolean;
Begin
    Result := LowerCase(Trim(ExtractJsonValue(Params, 'undo'))) = 'false';
End;

Function RowsVerifyOff(Params : String) : Boolean;
Begin
    Result := LowerCase(Trim(ExtractJsonValue(Params, 'verify'))) = 'false';
End;

Function RowsTakeRows(Spec : String; Params : String; Required : String;
    Ids : TStringList; Texts : TStringList; RS : TStringList; RE : TStringList;
    Keys : TStringList; Vals : TStringList; Types : TStringList;
    Var Code : String) : String;
Var
    Name, Text : String;
    SL : TStringList;
Begin
    Name := Trim(RowsJsonValue(Params, 'table_file'));
    If Name = '' Then
    Begin
        Text := RowsRowsText(Params);
        RowsProfMark('load');
        Result := RowsParseFlat(Spec, Text, Required, Ids, Texts, RS, RE,
            Keys, Vals, Types, Code);
        RowsProfMark('parse');
        Exit;
    End;
    Code := 'BAD_ROWS';
    If (Pos('\', Name) > 0) Or (Pos('/', Name) > 0) Or (Pos(':', Name) > 0)
        Or (Pos('..', Name) > 0) Then
    Begin
        Result := 'table_file is a file name in the bridge workspace, not a path: "'
            + Name + '"; nothing was changed';
        Exit;
    End;
    SL := TStringList.Create;
    Try
        If Not LoadTextFile(SL, WorkspaceDir + Name) Then
        Begin
            Result := 'table_file "' + Name + '" could not be read from the bridge '
                + 'workspace; nothing was changed';
            Exit;
        End;
        Text := SL.Text;
    Finally
        SL.Free;
    End;
    RowsProfMark('load');
    Result := RowsTableTake(Spec, Text, Ids, Texts, RS, RE, Keys, Vals, Types, Code);
    RowsProfMark('parse');
End;

Function RowsWriteReply(Doc : String; Kind : String; Rows : Integer; Written : Integer;
    Failed : Integer; Repeats : Integer; Results : TStringList; Note : String) : String;
Var
    Joined : String;
Begin
    RowsProfMark('write');
    Joined := RowsJoin(Results);
    RowsProfMark('reply');
    Result := '{"doc":"' + Doc + '","kind":"' + Kind + '"'
        + ',"rows":' + IntToStr(Rows)
        + ',"written":' + IntToStr(Written)
        + ',"failed":' + IntToStr(Failed)
        + ',"repeats":' + IntToStr(Repeats)
        + ',"results":[' + Joined + ']'
        + ',"note":"' + EscapeJsonString(Note) + '"'
        + RowsProfJson(0) + '}';
End;

Function RowsLayerUserName(Board : IPCB_Board; Lyr : TLayer) : String;
Var
    Stack : IPCB_LayerStack_V7;
    LayerObj : IPCB_LayerObject_V7;
Begin
    Result := '';
    If Board = Nil Then Exit;
    Try
        Stack := Board.LayerStack_V7;
        If Stack <> Nil Then
        Begin
            LayerObj := Stack.LayerObject_V7[Lyr];
            If LayerObj <> Nil Then Result := LayerObj.Name;
        End;
    Except
        Result := '';
    End;
End;

Function RowsArcSweep(StartAngle : Double; EndAngle : Double) : Double;
Var
    S : Double;
Begin
    S := EndAngle - StartAngle;
    While S <= 0 Do S := S + 360.0;
    While S > 360.0 Do S := S - 360.0;
    Result := S;
End;

Function RowsFocusedBoard(Var Path : String; Var Problem : String) : IPCB_Board;
Var
    Workspace : IWorkspace;
    Doc : IDocument;
    Kind, Have : String;
Begin
    Result := Nil;
    Problem := '';
    Path := '';
    Workspace := GetWorkspace;
    If Workspace = Nil Then
    Begin
        Problem := 'No workspace';
        Exit;
    End;
    Kind := '';
    Doc := Workspace.DM_FocusedDocument;
    If Doc <> Nil Then
    Begin
        Try Kind := UpperCase(Doc.DM_DocumentKind); Except End;
        Try Path := Doc.DM_FullPath; Except End;
    End;
    If Kind <> 'PCB' Then
    Begin
        Problem := 'The focused document is not a PcbDoc; rows doc=pcb works on the '
            + 'focused board only (focus it and retry)';
        Exit;
    End;
    { With a PcbDoc in front GetPCBBoardAnywhere takes its fast path, the    }
    { current board; the path is compared anyway, so another board is never }
    { answered for this one.                                                 }
    Result := GetPCBBoardAnywhere(0);
    If Result = Nil Then
    Begin
        Problem := 'No PCB board is focused';
        Exit;
    End;
    Have := '';
    Try Have := Result.FileName; Except End;
    If UpperCase(StringReplace(Have, '/', '\', -1))
        <> UpperCase(StringReplace(Path, '/', '\', -1)) Then
    Begin
        Problem := 'The board found (' + Have + ') is not the focused document ('
            + Path + '); nothing was done';
        Result := Nil;
    End;
End;

Function RowsOutlineOf(Region : IPCB_Region; XOrg : Integer; YOrg : Integer) : String;
Var
    Seg : TPolySegment;
    Contour : IPCB_Contour;
    I, N, Ix, Iy, Fx, Fy : Integer;
    Cx, Cy, Rad, A1, A2, Sweep, D1, D2, ToRad, Ex, Ey : Double;
    S : String;
Begin
    Result := '';
    N := 0;
    Try N := Region.ShapeSegmentCount; Except N := 0; End;
    ToRad := 3.14159265358979 / 180.0;
    S := '';
    Try
        If N > 0 Then
        Begin
            For I := 0 To N - 1 Do
            Begin
                Seg := Region.ShapeSegments(I);
                Ix := Seg.vx;
                Iy := Seg.vy;
                If S <> '' Then S := S + ';';
                S := S + IntToStr(Ix - XOrg) + ',' + IntToStr(Iy - YOrg);
                If Seg.Kind <> ePolySegmentLine Then
                Begin
                    Cx := Seg.cx * 1.0;
                    Cy := Seg.cy * 1.0;
                    Rad := Seg.Radius * 1.0;
                    A1 := Seg.Angle1;
                    A2 := Seg.Angle2;
                    Sweep := A2 - A1;
                    While Sweep <= 0 Do Sweep := Sweep + 360.0;
                    While Sweep > 360.0 Do Sweep := Sweep - 360.0;
                    { the vertex is the start of the arc: at Angle1 when it }
                    { runs counter-clockwise, at Angle2 when clockwise      }
                    Ex := Ix - (Cx + Rad * Cos(A1 * ToRad));
                    Ey := Iy - (Cy + Rad * Sin(A1 * ToRad));
                    D1 := Ex * Ex + Ey * Ey;
                    Ex := Ix - (Cx + Rad * Cos(A2 * ToRad));
                    Ey := Iy - (Cy + Rad * Sin(A2 * ToRad));
                    D2 := Ex * Ex + Ey * Ey;
                    If D2 < D1 Then Sweep := -Sweep;
                    S := S + ',' + IntToStr(Round(Sweep * 10000.0));
                End;
            End;
        End
        Else
        Begin
            Contour := Region.MainContour;
            N := Contour.Count;
            Fx := 0;  Fy := 0;
            For I := 1 To N Do
            Begin
                Ix := Contour.x[I];
                Iy := Contour.y[I];
                If I = 1 Then
                Begin
                    Fx := Ix;
                    Fy := Iy;
                End;
                { a contour that repeats its first point at the end }
                If (I = N) And (N > 3) And (Ix = Fx) And (Iy = Fy) Then Break;
                If S <> '' Then S := S + ';';
                S := S + IntToStr(Ix - XOrg) + ',' + IntToStr(Iy - YOrg);
            End;
        End;
    Except
        S := '';
    End;
    Result := S;
End;

Function RowsRegionArcs(Region : IPCB_Region) : Integer;
Var
    Seg : TPolySegment;
    I, N : Integer;
Begin
    Result := 0;
    Try
        N := Region.ShapeSegmentCount;
        For I := 0 To N - 1 Do
        Begin
            Seg := Region.ShapeSegments(I);
            If Seg.Kind <> ePolySegmentLine Then Inc(Result);
        End;
    Except
        Result := -1;
    End;
End;

Function RowsOutlineApply(Region : IPCB_Region; Text : String; XOrg : Integer;
    YOrg : Integer) : Boolean;
Var
    Xs, Ys, Ss : TStringList;
    Rest, Pt, A, B, C : String;
    Seg : TPolySegment;
    Contour : IPCB_Contour;
    I, J, N, Have, X1, Y1, X2, Y2 : Integer;
    AnyArc : Boolean;
    Sw, Dx, Dy, Dist, Half, H, Cx, Cy, Rad, Ang1, Ang2, ToRad : Double;
Begin
    Result := False;
    { a table file's values are not type-checked on the way in }
    If Not RowsOutlineOk(Text) Then Exit;
    ToRad := 3.14159265358979 / 180.0;
    Xs := TStringList.Create;
    Ys := TStringList.Create;
    Ss := TStringList.Create;
    Try
        AnyArc := False;
        Rest := Trim(Text);
        While Rest <> '' Do
        Begin
            I := Pos(';', Rest);
            If I > 0 Then
            Begin
                Pt := Trim(Copy(Rest, 1, I - 1));
                Rest := Trim(Copy(Rest, I + 1, Length(Rest)));
            End
            Else
            Begin
                Pt := Trim(Rest);
                Rest := '';
            End;
            I := Pos(',', Pt);
            A := Trim(Copy(Pt, 1, I - 1));
            B := Trim(Copy(Pt, I + 1, Length(Pt)));
            C := '0';
            I := Pos(',', B);
            If I > 0 Then
            Begin
                C := Trim(Copy(B, I + 1, Length(B)));
                B := Trim(Copy(B, 1, I - 1));
            End;
            If C = '' Then C := '0';
            Xs.Add(A);
            Ys.Add(B);
            Ss.Add(C);
            If C <> '0' Then AnyArc := True;
        End;
        N := Xs.Count;
        If N < 3 Then Exit;
        Try
            Have := 0;
            Try Have := Region.ShapeSegmentCount; Except Have := 0; End;
            If (Not AnyArc) And (Have = 0) Then
            Begin
                Contour := Region.MainContour.Replicate;
                Contour.Count := N;
                For I := 1 To N Do
                Begin
                    Contour.X[I] := XOrg + StrToInt(Xs.Strings[I - 1]);
                    Contour.Y[I] := YOrg + StrToInt(Ys.Strings[I - 1]);
                End;
                Region.SetOutlineContour(Contour);
                Result := True;
            End
            Else
            Begin
                Result := True;
                { every arc can be built, before the shape is touched }
                For I := 1 To N Do
                    If Ss.Strings[I - 1] <> '0' Then
                    Begin
                        J := I Mod N;
                        If (Xs.Strings[I - 1] = Xs.Strings[J]) And (Ys.Strings[I - 1] = Ys.Strings[J]) Then
                            Result := False;
                    End;
                If Result Then
                Begin
                    If Have > 0 Then Region.ShapeSegmentCount := 0;
                    For I := 1 To N Do
                    Begin
                        Seg := TPolySegment;
                        X1 := XOrg + StrToInt(Xs.Strings[I - 1]);
                        Y1 := YOrg + StrToInt(Ys.Strings[I - 1]);
                        Seg.vx := X1;
                        Seg.vy := Y1;
                        If Ss.Strings[I - 1] = '0' Then
                            Seg.Kind := ePolySegmentLine
                        Else
                        Begin
                            J := I Mod N;
                            X2 := XOrg + StrToInt(Xs.Strings[J]);
                            Y2 := YOrg + StrToInt(Ys.Strings[J]);
                            Sw := StrToInt(Ss.Strings[I - 1]) / 10000.0;
                            Dx := (X2 * 1.0) - (X1 * 1.0);
                            Dy := (Y2 * 1.0) - (Y1 * 1.0);
                            Dist := Sqrt(Dx * Dx + Dy * Dy);
                            Half := Sw * ToRad / 2.0;
                            H := Dist * Cos(Half) / (2.0 * Sin(Half));
                            Cx := ((X1 * 1.0) + (X2 * 1.0)) / 2.0 - H * Dy / Dist;
                            Cy := ((Y1 * 1.0) + (Y2 * 1.0)) / 2.0 + H * Dx / Dist;
                            Rad := Dist / (2.0 * Abs(Sin(Half)));
                            Ang1 := ArcTan2((Y1 * 1.0) - Cy, (X1 * 1.0) - Cx) / ToRad;
                            If Ang1 < 0 Then Ang1 := Ang1 + 360.0;
                            Ang2 := ArcTan2((Y2 * 1.0) - Cy, (X2 * 1.0) - Cx) / ToRad;
                            If Ang2 < 0 Then Ang2 := Ang2 + 360.0;
                            Seg.Kind := ePolySegmentArc;
                            Seg.cx := Round(Cx);
                            Seg.cy := Round(Cy);
                            Seg.Radius := Round(Rad);
                            If Sw > 0 Then
                            Begin
                                Seg.Angle1 := Ang1;
                                Seg.Angle2 := Ang2;
                            End
                            Else
                            Begin
                                Seg.Angle1 := Ang2;
                                Seg.Angle2 := Ang1;
                            End;
                        End;
                        Region.ShapeSegmentCount := I;
                        Region.ShapeSegments[I - 1] := Seg;
                    End;
                    Region.UpdateContourFromShape(True);
                End;
            End;
        Except
            Result := False;
        End;
    Finally
        Xs.Free;
        Ys.Free;
        Ss.Free;
    End;
End;

Function RowsRegionOwnGet(Region : IPCB_Region; Field : String; XOrg : Integer;
    YOrg : Integer) : String;
Var
    V : String;
    Rect : TCoordRect;
    L, B, R, T, N : Integer;
Begin
    V := '';
    Try
        If Field = 'outline' Then V := RowsOutlineOf(Region, XOrg, YOrg)
        Else If Field = 'name' Then V := Region.Name
        Else If Field = 'region_kind' Then V := IntToStr(Region.Kind)
        Else If Field = 'holes' Then V := IntToStr(Region.HoleCount)
        Else If Field = 'arcs' Then
        Begin
            N := RowsRegionArcs(Region);
            If N >= 0 Then V := IntToStr(N);
        End
        Else If (Field = 'left') Or (Field = 'bottom') Or (Field = 'right') Or (Field = 'top') Then
        Begin
            Rect := Region.BoundingRectangle;
            L := Rect.Left;
            B := Rect.Bottom;
            R := Rect.Right;
            T := Rect.Top;
            If Field = 'left' Then V := IntToStr(L - XOrg)
            Else If Field = 'bottom' Then V := IntToStr(B - YOrg)
            Else If Field = 'right' Then V := IntToStr(R - XOrg)
            Else V := IntToStr(T - YOrg);
        End;
    Except
        V := '';
    End;
    Result := V;
End;

Function RowsRegionSet(Region : IPCB_Region; Field : String; Value : String;
    XOrg : Integer; YOrg : Integer; Layer : TLayer) : Boolean;
Begin
    Result := True;
    Try
        If Field = 'layer' Then Region.Layer := Layer
        Else If Field = 'outline' Then Result := RowsOutlineApply(Region, Value, XOrg, YOrg)
        Else If Field = 'name' Then Region.Name := Value
        Else Result := False;
    Except
        Result := False;
    End;
End;
