{ SPDX-License-Identifier: Apache-2.0 }
{ Copyright (c) 2026 George Saliba <george.saliba@salitronic.com>                                      }
{ Modified by eda-ai-agent contributors for the Altium-only bridge. }

Var
    _NextStepStr, _PropertyDiagStr, _DeleteFaultStr, _DeleteKeptStr : String;
    _SchWritesLanded : Integer;

Function MilsToCoordF(Mils : Double) : TCoord;
Begin
    Result := Round(Mils * 10000);  // 1 mil = 10000 internal units, keeps 1e-4 mil
End;

Function CoordToMilsF(Coord : TCoord) : Double;
Begin
    Result := Coord / 10000;
End;

Function CoordToMM(Coord : TCoord) : Double;
Begin
    Result := Coord * 25.4 / 10000000;
End;

Function AltiumVersionCode(Dummy : Integer) : Integer;
Var
    Ver, Rest : String;
    Major, Minor : Integer;
Begin
    Ver := '';
    Try Ver := Client.GetProductVersion; Except Ver := ''; End;
    Result := 0;
    If Pos('.', Ver) < 2 Then Exit;
    Major := StrToIntDef(Copy(Ver, 1, Pos('.', Ver) - 1), 0);
    Rest := Copy(Ver, Pos('.', Ver) + 1, Length(Ver));
    If Pos('.', Rest) > 0 Then Rest := Copy(Rest, 1, Pos('.', Rest) - 1);
    Minor := StrToIntDef(Rest, 0);
    Result := Major * 100 + Minor;
End;

Function PadCustomShapeSupported(Dummy : Integer) : Boolean;
Begin
    Result := AltiumVersionCode(0) >= 2208;
End;

Function ShapeIsCustom(S : Integer) : Boolean;
Begin
    Result := False;
    If Not PadCustomShapeSupported(0) Then Exit;
    Result := S = eCustomShape;
End;

Function UnitsProblem(Units : String) : String;
Var
    U : String;
Begin
    Result := '';
    U := LowerCase(Trim(Units));
    If (U <> '') And (U <> 'mil') And (U <> 'mils') And (U <> 'mm') Then
        Result := 'Unknown units: ' + Units + '. Use mil or mm.';
End;

Function BoolToJsonStr(Value : Boolean) : String;
Begin
    If Value Then Result := 'true'
    Else Result := 'false';
End;

Function FilterOpPos(Condition : String) : Integer;
Var
    I : Integer;
Begin
    Result := 0;
    For I := 1 To Length(Condition) Do
        If Pos(Copy(Condition, I, 1), '=!<>~') > 0 Then
        Begin
            Result := I;
            Exit;
        End;
End;

Function FilterOpText(Condition : String) : String;
Var
    P : Integer;
    Two, One : String;
Begin
    Result := '';
    P := FilterOpPos(Condition);
    If P = 0 Then Exit;
    Two := Copy(Condition, P, 2);
    One := Copy(Condition, P, 1);
    If One <> '!' Then Result := One;
    If (Two = '!=') Or (Two = '<=') Or (Two = '>=') Or (Two = '!~') Then
        Result := Two;
End;

Function FloatToJsonStr(Value : Double) : String;
Var
    Sep, Ch, Swapped : String;
    I : Integer;
Begin
    { Locale-agnostic float -> string. Delphi FloatToStr respects the global
      DecimalSeparator, so on a comma-decimal system it produces '90,0',
      which is not valid JSON.

      NO GLOBAL IS MUTATED. This used to set DecimalSeparator to '.' for the
      duration of the call and restore it after. That works, but it leaves a
      window in which a global the whole application shares has been changed
      underneath it, and the window gets wider every time another call site
      starts using this wrapper. Converting first and swapping the separator
      character afterwards has no window at all.

      Swapping is complete because FloatToStr emits only digits, a sign, an
      exponent 'E' and the single decimal separator. It never emits a
      thousands separator, which is FloatToStrF with ffNumber.

      NAN AND INF ARE NOT JSON. FloatToStr writes them for a failed
      computation, and the whole reply then failed to parse, which the
      bridge could only report as a crash mid-write. They go out as null. }
    Result := FloatToStr(Value);
    If (Pos('NAN', UpperCase(Result)) > 0) Or (Pos('INF', UpperCase(Result)) > 0) Then
    Begin
        Result := 'null';
        Exit;
    End;
    Sep := DecimalSeparator;
    If Sep <> '.' Then
    Begin
        Swapped := '';
        For I := 1 To Length(Result) Do
        Begin
            Ch := Copy(Result, I, 1);
            If Ch = Sep Then Ch := '.';
            Swapped := Swapped + Ch;
        End;
        Result := Swapped;
    End;
End;

Function HexNibble(N : Integer) : String;
Begin
    If N < 10 Then Result := Chr(Ord('0') + N)
    Else Result := Chr(Ord('A') + (N - 10));
End;

Function CodeUnitHex4(B : Integer) : String;
Begin
    Result := HexNibble((B Shr 12) And $F) + HexNibble((B Shr 8) And $F)
        + HexNibble((B Shr 4) And $F) + HexNibble(B And $F);
End;

Function EscapeJsonString(S : String) : String;
Var
    Tmp : String;
    I, O : Integer;
    Ch : String;
    NeedsCharLoop : Boolean;
Begin
    Result := '';
    // Defensive conversion: DelphiScript lets Variants flow into a
    // parameter declared `String`. If a caller accidentally passes a
    // compound interface (e.g. Comp.Designator returning ISch_Parameter),
    // the implicit Dispatch->OleStr conversion fails. Wrap so a bad caller
    // gets an empty string instead of crashing the polling loop.
    Try
        Tmp := S;
    Except
        Exit;
    End;

    // Fast path: scan once for any byte that needs the slow per-char loop.
    // The vast majority of escaped strings are pure ASCII (designators,
    // file paths, layer names) and stay on the fast path.
    NeedsCharLoop := False;
    For I := 1 To Length(Tmp) Do
    Begin
        O := Ord(Tmp[I]);
        If (O >= 128) Or ((O < 32) And (O <> 9) And (O <> 10) And (O <> 13)) Then
        Begin
            NeedsCharLoop := True;
            Break;
        End;
    End;

    If Not NeedsCharLoop Then
    Begin
        Tmp := StringReplace(Tmp, '\', '\\', -1);
        Tmp := StringReplace(Tmp, '"', '\"', -1);
        Tmp := StringReplace(Tmp, #13, '\r', -1);
        Tmp := StringReplace(Tmp, #10, '\n', -1);
        Tmp := StringReplace(Tmp, #9, '\t', -1);
        Result := Tmp;
        Exit;
    End;

    // Slow path: char-by-char with \uXXXX for any non-ASCII character, all
    // four digits of its UTF-16 code unit. The escape produces valid JSON
    // consumable as UTF-8 by any reader, so the response file is always
    // pure ASCII whatever codepage SaveToFile writes in.
    For I := 1 To Length(Tmp) Do
    Begin
        Ch := Copy(Tmp, I, 1);
        O := Ord(Ch[1]);
        If O >= 128 Then
            Result := Result + '\u' + CodeUnitHex4(O)
        Else If O = Ord('\') Then Result := Result + '\\'
        Else If O = Ord('"') Then Result := Result + '\"'
        Else If O = 13 Then Result := Result + '\r'
        Else If O = 10 Then Result := Result + '\n'
        Else If O = 9 Then Result := Result + '\t'
        Else If O = 8 Then Result := Result + '\b'
        Else If O = 12 Then Result := Result + '\f'
        Else If O < 32 Then Result := Result + '\u' + CodeUnitHex4(O)
        Else Result := Result + Ch;
    End;
End;

Function JsonStr(Name, Value : String) : String;
Begin
    Result := '"' + EscapeJsonString(Name) + '":"' + EscapeJsonString(Value) + '"';
End;

Procedure ResetNextStep(Dummy : Integer);
Begin
    _NextStepStr := '';
End;

Function AppendEnvelopeField(Envelope : String; FieldJson : String) : String;
Var
    L : Integer;
Begin
    Result := Envelope;
    If (FieldJson = '') Or (Envelope = '') Then Exit;
    L := Length(Envelope);
    If Copy(Envelope, L, 1) <> '}' Then Exit;
    Result := Copy(Envelope, 1, L - 1) + ',' + FieldJson + '}';
End;

Function CurrentFocusedDocPath(Dummy : Integer): String;
Var
    Workspace : IWorkspace;
    Doc : IDocument;
    View : IServerDocumentView;
Begin
    Result := '';
    Try
        Workspace := GetWorkspace;
        If Workspace <> Nil Then
        Begin
            Doc := Workspace.DM_FocusedDocument;
            If Doc <> Nil Then Result := Doc.DM_FullPath;
        End;
    Except End;
    If Result <> '' Then Exit;
    { No focused document: the editor's current view still names the one }
    { on screen, a free library outside every project included.          }
    Try
        View := Client.CurrentView;
        If View <> Nil Then Result := View.OwnerDocument.FileName;
    Except Result := ''; End;
End;

Function JsonInt(Name : String; Value : Integer) : String;
Begin
    Result := '"' + EscapeJsonString(Name) + '":' + IntToStr(Value);
End;

Function JsonFloat(Name : String; Value : Double) : String;
Begin
    Result := '"' + EscapeJsonString(Name) + '":' + FloatToJsonStr(Value);
End;

Function JsonBool(Name : String; Value : Boolean) : String;
Begin
    Result := '"' + EscapeJsonString(Name) + '":' + BoolToJsonStr(Value);
End;

Function JsonRaw(Name, RawValue : String) : String;
Begin
    { For nested objects/arrays already serialized as a string. Caller is    }
    { responsible for emitting valid JSON in RawValue (no escaping).         }
    Result := '"' + EscapeJsonString(Name) + '":' + RawValue;
End;

Function JsonObj(Body : String) : String;
Begin
    Result := '{' + Body + '}';
End;

Function IsFloatStr(S : String) : Boolean;
Var
    I, StartPos : Integer;
    Dots, Digits, Exponents : Integer;
    Ch : String;
Begin
    S := Trim(S);
    Result := False;
    If S = '' Then Exit;
    StartPos := 1;
    If (S[1] = '-') Or (S[1] = '+') Then StartPos := 2;
    If StartPos > Length(S) Then Exit;

    Dots := 0;
    Digits := 0;
    Exponents := 0;
    For I := StartPos To Length(S) Do
    Begin
        Ch := Copy(S, I, 1);
        If (Ch >= '0') And (Ch <= '9') Then
            Digits := Digits + 1
        Else If Ch = '.' Then
        Begin
            Dots := Dots + 1;
            If Dots > 1 Then Exit;
            If Exponents > 0 Then Exit;   { 1e5.5 is not a number }
        End
        Else If (Ch = 'e') Or (Ch = 'E') Then
        Begin
            Exponents := Exponents + 1;
            If Exponents > 1 Then Exit;
            If Digits = 0 Then Exit;      { 'e5' has no mantissa }
            { A sign may follow the exponent, and a digit must. }
            If I = Length(S) Then Exit;
            Ch := Copy(S, I + 1, 1);
            If (Ch = '-') Or (Ch = '+') Then
            Begin
                If I + 1 = Length(S) Then Exit;
                Ch := Copy(S, I + 2, 1);
            End;
            If (Ch < '0') Or (Ch > '9') Then Exit;
        End
        Else
            Exit;                          { anything else is not a number }
    End;
    Result := Digits > 0;
End;

Function ViaStructureName(N : Integer) : String;
Begin
    Result := '';
    If N = 0 Then Result := 'none'
    Else If N = 1 Then Result := 'type1a'
    Else If N = 2 Then Result := 'type1b'
    Else If N = 3 Then Result := 'type2a'
    Else If N = 4 Then Result := 'type2b'
    Else If N = 5 Then Result := 'type3a'
    Else If N = 6 Then Result := 'type3b'
    Else If N = 7 Then Result := 'type4a'
    Else If N = 8 Then Result := 'type4b'
    Else If N = 9 Then Result := 'type5'
    Else If N = 10 Then Result := 'type6a'
    Else If N = 11 Then Result := 'type6b'
    Else If N = 12 Then Result := 'type7';
End;

Function ViaStructureCode(S : String) : Integer;
Var
    T, Ch : String;
    I, N : Integer;
    AllDigits : Boolean;
Begin
    Result := -1;
    T := LowerCase(Trim(S));
    T := StringReplace(T, ' ', '', -1);
    T := StringReplace(T, '-', '', -1);
    T := StringReplace(T, '_', '', -1);
    If T = '' Then Exit;
    AllDigits := True;
    For I := 1 To Length(T) Do
    Begin
        Ch := Copy(T, I, 1);
        If (Ch < '0') Or (Ch > '9') Then AllDigits := False;
    End;
    If AllDigits Then
    Begin
        { At most two digits before StrToInt, which raises past 32 bits. }
        If Length(T) > 2 Then Exit;
        N := StrToInt(T);
        If N <= 12 Then Result := N;
        Exit;
    End;
    If T = 'none' Then
    Begin
        Result := 0;
        Exit;
    End;
    If Copy(T, 1, 4) = 'type' Then T := Copy(T, 5, Length(T));
    For N := 1 To 12 Do
        If Copy(ViaStructureName(N), 5, 2) = T Then Result := N;
End;

Function ViaStructureOf(Via : IPCB_Via) : Integer;
Var
    VS : IPCB_ViaStructure;
    Code : Integer;
Begin
    Result := -1;
    { Library via reads ask this on any Altium. Where a version lacks the  }
    { member, asking stops the script, so an older one answers unreadable. }
    Code := AltiumVersionCode(0);
    If (Code > 0) And (Code < 2500) Then Exit;
    VS := Nil;
    Try VS := Via.ViaStructure; Except Exit; End;
    If VS = Nil Then
        Result := 0
    Else
        Try Result := VS.StructureType; Except Result := -1; End;
End;

Function ViaStructureSet(Via : IPCB_Via; N : Integer) : Boolean;
Begin
    Result := False;
    { The write has run on AD 26 only. An undeclared member stops the      }
    { script past any Try, so an older Altium is not asked.                }
    If AltiumVersionCode(0) < 2600 Then Exit;
    Try Via.ViaStructureType := N; Except Exit; End;
    Result := ViaStructureOf(Via) = N;
End;

Function IsIntStr(S : String) : Boolean;
Var
    I, StartPos : Integer;
Begin
    S := Trim(S);
    Result := False;
    If S = '' Then Exit;
    StartPos := 1;
    If S[1] = '-' Then StartPos := 2;
    If StartPos > Length(S) Then Exit;   { a lone '-' is not an integer }
    For I := StartPos To Length(S) Do
        If (S[I] < '0') Or (S[I] > '9') Then Exit;
    Result := True;
End;

Function StripChar(S : String; C : Char) : String;
Var
    I : Integer;
Begin
    Result := '';
    For I := 1 To Length(S) Do
        If S[I] <> C Then Result := Result + S[I];
End;

Function StrToFloatDef(S : String; Default : Double) : Double;
Var
    Sep, Ch, Work : String;
    I : Integer;
Begin
    { Locale-agnostic float parsing. JSON always uses '.' as the decimal      }
    { separator regardless of the user's Windows regional settings, but Delphi}
    { StrToFloat respects the global DecimalSeparator, so on a system with    }
    { comma-as-decimal (much of Europe) parsing "90.0" silently fails and     }
    { the default value comes back instead. The string is reshaped into the   }
    { form THIS locale parses and the global is never touched; forcing the    }
    { separator and restoring it was the earlier approach and is now          }
    { forbidden by test_the_wrappers_do_not_mutate_the_global_separator.      }
    If (S = '') Or (S = 'null') Then
    Begin
        Result := Default;
        Exit;
    End;
    { PRE-CHECKED, not merely guarded. The Try/Except below cannot save
      the session: the script IDE breaks on the exception before the
      handler runs, so a value like 'abc' halts on the StrToFloat line
      behind an EConvertError dialog and the polling loop stops with it.
      StrToIntDef has carried this pre-check for the same reason. }
    If Not IsFloatStr(S) Then
    Begin
        Result := Default;
        Exit;
    End;

    { IsFloatStr above guarantees S is in dot form, so the conversion is
      done by putting it into the form THIS locale parses rather than by
      forcing the locale to match the string. Same reasoning as the emit
      side: no global is touched, so there is no window.

      The Try/Except is kept as a backstop and should now be unreachable:
      a pre-validated, locale-formed string does not raise EConvertError.
      It is deliberately not relied on, because the script engine surfaces
      an RTL conversion error as a modal before the handler runs. }
    Sep := DecimalSeparator;
    Work := S;
    If Sep <> '.' Then
    Begin
        Work := '';
        For I := 1 To Length(S) Do
        Begin
            Ch := Copy(S, I, 1);
            If Ch = '.' Then Ch := Sep;
            Work := Work + Ch;
        End;
    End;

    Try
        Result := StrToFloat(Work);
    Except
        Result := Default;
    End;
End;

Function FilterWildMatch(Actual, Pattern : String) : Boolean;
Var
    S, P, PC : String;
    SPos, PPos, StarP, StarS, SLen, PLen : Integer;
Begin
    S := UpperCase(Actual);
    P := UpperCase(Pattern);
    SLen := Length(S);
    PLen := Length(P);
    SPos := 1;
    PPos := 1;
    StarP := 0;
    StarS := 0;
    While SPos <= SLen Do
    Begin
        PC := '';
        If PPos <= PLen Then PC := Copy(P, PPos, 1);
        If PC = '*' Then
        Begin
            StarP := PPos;
            StarS := SPos;
            Inc(PPos);
        End
        Else If (PC <> '') And ((PC = '?') Or (PC = Copy(S, SPos, 1))) Then
        Begin
            Inc(SPos);
            Inc(PPos);
        End
        Else If StarP > 0 Then
        Begin
            { the last * takes one more character; retry from after it }
            PPos := StarP + 1;
            Inc(StarS);
            SPos := StarS;
        End
        Else
        Begin
            Result := False;
            Exit;
        End;
    End;
    While (PPos <= PLen) And (Copy(P, PPos, 1) = '*') Do Inc(PPos);
    Result := PPos > PLen;
End;

Function FilterNumbersEqual(Actual, Expected : String) : Boolean;
Var
    A, E, Ch : String;
    I : Integer;
Begin
    Result := False;
    A := '';
    For I := 1 To Length(Actual) Do
    Begin
        Ch := Copy(Actual, I, 1);
        If Ch = ',' Then Ch := '.';
        A := A + Ch;
    End;
    E := '';
    For I := 1 To Length(Expected) Do
    Begin
        Ch := Copy(Expected, I, 1);
        If Ch = ',' Then Ch := '.';
        E := E + Ch;
    End;
    A := Trim(A);
    E := Trim(E);
    If Not IsFloatStr(A) Then Exit;
    If Not IsFloatStr(E) Then Exit;
    Result := Abs(StrToFloatDef(A, 0) - StrToFloatDef(E, 0)) < 0.00005;
End;

Function FilterOpHolds(Op, Actual, Expected : String; Equal : Boolean) : Boolean;
Var
    A, E, Ch : String;
    I : Integer;
    AV, EV : Double;
Begin
    If Op = '=' Then Begin Result := Equal; Exit; End;
    If Op = '!=' Then Begin Result := Not Equal; Exit; End;
    If Op = '~' Then Begin Result := FilterWildMatch(Actual, Expected); Exit; End;
    If Op = '!~' Then Begin Result := Not FilterWildMatch(Actual, Expected); Exit; End;
    Result := False;
    A := '';
    For I := 1 To Length(Actual) Do
    Begin
        Ch := Copy(Actual, I, 1);
        If Ch = ',' Then Ch := '.';
        A := A + Ch;
    End;
    E := '';
    For I := 1 To Length(Expected) Do
    Begin
        Ch := Copy(Expected, I, 1);
        If Ch = ',' Then Ch := '.';
        E := E + Ch;
    End;
    A := Trim(A);
    E := Trim(E);
    If Not IsFloatStr(A) Then Exit;
    If Not IsFloatStr(E) Then Exit;
    AV := StrToFloatDef(A, 0);
    EV := StrToFloatDef(E, 0);
    If Op = '<' Then Result := AV < EV;
    If Op = '>' Then Result := AV > EV;
    If Op = '<=' Then Result := AV <= EV;
    If Op = '>=' Then Result := AV >= EV;
End;

Function StrToIntDef(S : String; Default : Integer) : Integer;
Begin
    { Guard the conversion: a non-integer value (blank, 'null', or a symbolic  }
    { token like 'eElectricOutput') returns Default WITHOUT calling StrToInt,  }
    { so no EConvertError is raised. The Try/Except stays as a backstop.       }
    If Not IsIntStr(S) Then
        Result := Default
    Else
    Begin
        Try
            Result := StrToInt(S);
        Except
            Result := Default;
        End;
    End;
End;

Function GetLayerFromString(LayerStr : String) : TLayer;
Begin
    Case LayerStr Of
        'TopLayer':        Result := eTopLayer;
        'MidLayer1':       Result := eMidLayer1;
        'MidLayer2':       Result := eMidLayer2;
        'MidLayer3':       Result := eMidLayer3;
        'MidLayer4':       Result := eMidLayer4;
        'MidLayer5':       Result := eMidLayer5;
        'MidLayer6':       Result := eMidLayer6;
        'MidLayer7':       Result := eMidLayer7;
        'MidLayer8':       Result := eMidLayer8;
        'MidLayer9':       Result := eMidLayer9;
        'MidLayer10':      Result := eMidLayer10;
        'MidLayer11':      Result := eMidLayer11;
        'MidLayer12':      Result := eMidLayer12;
        'MidLayer13':      Result := eMidLayer13;
        'MidLayer14':      Result := eMidLayer14;
        'MidLayer15':      Result := eMidLayer15;
        'MidLayer16':      Result := eMidLayer16;
        'MidLayer17':      Result := eMidLayer17;
        'MidLayer18':      Result := eMidLayer18;
        'MidLayer19':      Result := eMidLayer19;
        'MidLayer20':      Result := eMidLayer20;
        'MidLayer21':      Result := eMidLayer21;
        'MidLayer22':      Result := eMidLayer22;
        'MidLayer23':      Result := eMidLayer23;
        'MidLayer24':      Result := eMidLayer24;
        'MidLayer25':      Result := eMidLayer25;
        'MidLayer26':      Result := eMidLayer26;
        'MidLayer27':      Result := eMidLayer27;
        'MidLayer28':      Result := eMidLayer28;
        'MidLayer29':      Result := eMidLayer29;
        'MidLayer30':      Result := eMidLayer30;
        'BottomLayer':     Result := eBottomLayer;
        'TopOverlay':      Result := eTopOverlay;
        'BottomOverlay':   Result := eBottomOverlay;
        'TopPaste':        Result := eTopPaste;
        'BottomPaste':     Result := eBottomPaste;
        'TopSolder':       Result := eTopSolder;
        'BottomSolder':    Result := eBottomSolder;
        'InternalPlane1':  Result := eInternalPlane1;
        'InternalPlane2':  Result := eInternalPlane2;
        'InternalPlane3':  Result := eInternalPlane3;
        'InternalPlane4':  Result := eInternalPlane4;
        'InternalPlane5':  Result := eInternalPlane5;
        'InternalPlane6':  Result := eInternalPlane6;
        'InternalPlane7':  Result := eInternalPlane7;
        'InternalPlane8':  Result := eInternalPlane8;
        'InternalPlane9':  Result := eInternalPlane9;
        'InternalPlane10': Result := eInternalPlane10;
        'InternalPlane11': Result := eInternalPlane11;
        'InternalPlane12': Result := eInternalPlane12;
        'InternalPlane13': Result := eInternalPlane13;
        'InternalPlane14': Result := eInternalPlane14;
        'InternalPlane15': Result := eInternalPlane15;
        'InternalPlane16': Result := eInternalPlane16;
        'DrillGuide':      Result := eDrillGuide;
        'DrillDrawing':    Result := eDrillDrawing;
        'MultiLayer':      Result := eMultiLayer;
        'Mechanical1':     Result := eMechanical1;
        'Mechanical2':     Result := eMechanical2;
        'Mechanical3':     Result := eMechanical3;
        'Mechanical4':     Result := eMechanical4;
        'Mechanical5':     Result := eMechanical5;
        'Mechanical6':     Result := eMechanical6;
        'Mechanical7':     Result := eMechanical7;
        'Mechanical8':     Result := eMechanical8;
        'Mechanical9':     Result := eMechanical9;
        'Mechanical10':    Result := eMechanical10;
        'Mechanical11':    Result := eMechanical11;
        'Mechanical12':    Result := eMechanical12;
        'Mechanical13':    Result := eMechanical13;
        'Mechanical14':    Result := eMechanical14;
        'Mechanical15':    Result := eMechanical15;
        'Mechanical16':    Result := eMechanical16;
        'KeepOutLayer':    Result := eKeepOutLayer;
    Else
        Result := eTopLayer;
    End;
End;

Function GetLayerString(Layer : TLayer) : String;
Begin
    If Layer = eTopLayer Then Result := 'TopLayer'
    Else If Layer = eMidLayer1 Then Result := 'MidLayer1'
    Else If Layer = eMidLayer2 Then Result := 'MidLayer2'
    Else If Layer = eMidLayer3 Then Result := 'MidLayer3'
    Else If Layer = eMidLayer4 Then Result := 'MidLayer4'
    Else If Layer = eMidLayer5 Then Result := 'MidLayer5'
    Else If Layer = eMidLayer6 Then Result := 'MidLayer6'
    Else If Layer = eMidLayer7 Then Result := 'MidLayer7'
    Else If Layer = eMidLayer8 Then Result := 'MidLayer8'
    Else If Layer = eMidLayer9 Then Result := 'MidLayer9'
    Else If Layer = eMidLayer10 Then Result := 'MidLayer10'
    Else If Layer = eMidLayer11 Then Result := 'MidLayer11'
    Else If Layer = eMidLayer12 Then Result := 'MidLayer12'
    Else If Layer = eMidLayer13 Then Result := 'MidLayer13'
    Else If Layer = eMidLayer14 Then Result := 'MidLayer14'
    Else If Layer = eMidLayer15 Then Result := 'MidLayer15'
    Else If Layer = eMidLayer16 Then Result := 'MidLayer16'
    Else If Layer = eMidLayer17 Then Result := 'MidLayer17'
    Else If Layer = eMidLayer18 Then Result := 'MidLayer18'
    Else If Layer = eMidLayer19 Then Result := 'MidLayer19'
    Else If Layer = eMidLayer20 Then Result := 'MidLayer20'
    Else If Layer = eMidLayer21 Then Result := 'MidLayer21'
    Else If Layer = eMidLayer22 Then Result := 'MidLayer22'
    Else If Layer = eMidLayer23 Then Result := 'MidLayer23'
    Else If Layer = eMidLayer24 Then Result := 'MidLayer24'
    Else If Layer = eMidLayer25 Then Result := 'MidLayer25'
    Else If Layer = eMidLayer26 Then Result := 'MidLayer26'
    Else If Layer = eMidLayer27 Then Result := 'MidLayer27'
    Else If Layer = eMidLayer28 Then Result := 'MidLayer28'
    Else If Layer = eMidLayer29 Then Result := 'MidLayer29'
    Else If Layer = eMidLayer30 Then Result := 'MidLayer30'
    Else If Layer = eBottomLayer Then Result := 'BottomLayer'
    Else If Layer = eTopOverlay Then Result := 'TopOverlay'
    Else If Layer = eBottomOverlay Then Result := 'BottomOverlay'
    Else If Layer = eTopPaste Then Result := 'TopPaste'
    Else If Layer = eBottomPaste Then Result := 'BottomPaste'
    Else If Layer = eTopSolder Then Result := 'TopSolder'
    Else If Layer = eBottomSolder Then Result := 'BottomSolder'
    Else If Layer = eInternalPlane1 Then Result := 'InternalPlane1'
    Else If Layer = eInternalPlane2 Then Result := 'InternalPlane2'
    Else If Layer = eInternalPlane3 Then Result := 'InternalPlane3'
    Else If Layer = eInternalPlane4 Then Result := 'InternalPlane4'
    Else If Layer = eInternalPlane5 Then Result := 'InternalPlane5'
    Else If Layer = eInternalPlane6 Then Result := 'InternalPlane6'
    Else If Layer = eInternalPlane7 Then Result := 'InternalPlane7'
    Else If Layer = eInternalPlane8 Then Result := 'InternalPlane8'
    Else If Layer = eInternalPlane9 Then Result := 'InternalPlane9'
    Else If Layer = eInternalPlane10 Then Result := 'InternalPlane10'
    Else If Layer = eInternalPlane11 Then Result := 'InternalPlane11'
    Else If Layer = eInternalPlane12 Then Result := 'InternalPlane12'
    Else If Layer = eInternalPlane13 Then Result := 'InternalPlane13'
    Else If Layer = eInternalPlane14 Then Result := 'InternalPlane14'
    Else If Layer = eInternalPlane15 Then Result := 'InternalPlane15'
    Else If Layer = eInternalPlane16 Then Result := 'InternalPlane16'
    Else If Layer = eDrillGuide Then Result := 'DrillGuide'
    Else If Layer = eDrillDrawing Then Result := 'DrillDrawing'
    Else If Layer = eMultiLayer Then Result := 'MultiLayer'
    Else If Layer = eMechanical1 Then Result := 'Mechanical1'
    Else If Layer = eMechanical2 Then Result := 'Mechanical2'
    Else If Layer = eMechanical3 Then Result := 'Mechanical3'
    Else If Layer = eMechanical4 Then Result := 'Mechanical4'
    Else If Layer = eMechanical5 Then Result := 'Mechanical5'
    Else If Layer = eMechanical6 Then Result := 'Mechanical6'
    Else If Layer = eMechanical7 Then Result := 'Mechanical7'
    Else If Layer = eMechanical8 Then Result := 'Mechanical8'
    Else If Layer = eMechanical9 Then Result := 'Mechanical9'
    Else If Layer = eMechanical10 Then Result := 'Mechanical10'
    Else If Layer = eMechanical11 Then Result := 'Mechanical11'
    Else If Layer = eMechanical12 Then Result := 'Mechanical12'
    Else If Layer = eMechanical13 Then Result := 'Mechanical13'
    Else If Layer = eMechanical14 Then Result := 'Mechanical14'
    Else If Layer = eMechanical15 Then Result := 'Mechanical15'
    Else If Layer = eMechanical16 Then Result := 'Mechanical16'
    Else If Layer = eKeepOutLayer Then Result := 'KeepOutLayer'
    Else Result := 'Unknown';
End;

Function LayerDisplayName(Layer : TLayer) : String;
Var
    Base, Back : TLayer;
    N : Integer;
Begin
    Result := GetLayerString(Layer);
    If Result <> 'Unknown' Then Exit;
    Try
        Base := LayerUtils.MechanicalLayer(17);
        N := 17 + (Layer - Base);
        If (N >= 17) And (N <= 1024) Then
        Begin
            Back := LayerUtils.MechanicalLayer(N);
            If Back = Layer Then Result := 'Mechanical' + IntToStr(N);
        End;
    Except
        Result := 'Unknown';
    End;
End;

Function NormalizeTypeName(S : String) : String;
Begin
    Result := LowerCase(S);
    Result := StringReplace(Result, ' ', '', -1);
    Result := StringReplace(Result, '_', '', -1);
    Result := StringReplace(Result, '-', '', -1);
    { The leading 'e' is Altium's convention and the first thing a caller
      drops. A name that itself starts with 'e' (ellipse) loses its own
      first letter, so a caller that must match the bare name checks it
      before normalizing. }
    If (Length(Result) > 1) And (Copy(Result, 1, 1) = 'e') Then
        Result := Copy(Result, 2, Length(Result));
End;

Function ObjectTypeFromStringPCB(TypeStr : String) : Integer;
Var
    N : String;
Begin
    Result := -1;
    { Both the Altium spelling and the obvious one. "trackobject" and
      "track" both arrive here as the same normalised word. }
    N := NormalizeTypeName(TypeStr);
    If N = 'trackobject'         Then Result := eTrackObject
    Else If N = 'track'          Then Result := eTrackObject
    Else If N = 'padobject'      Then Result := ePadObject
    Else If N = 'pad'            Then Result := ePadObject
    Else If N = 'viaobject'      Then Result := eViaObject
    Else If N = 'via'            Then Result := eViaObject
    Else If N = 'componentobject' Then Result := eComponentObject
    Else If N = 'component'      Then Result := eComponentObject
    Else If N = 'arcobject'      Then Result := eArcObject
    Else If N = 'arc'            Then Result := eArcObject
    Else If N = 'fillobject'     Then Result := eFillObject
    Else If N = 'fill'           Then Result := eFillObject
    Else If N = 'textobject'     Then Result := eTextObject
    Else If N = 'text'           Then Result := eTextObject
    Else If N = 'polyobject'     Then Result := ePolyObject
    Else If N = 'poly'           Then Result := ePolyObject
    Else If N = 'polygon'        Then Result := ePolyObject
    Else If N = 'regionobject'   Then Result := eRegionObject
    Else If N = 'region'         Then Result := eRegionObject
    Else If N = 'ruleobject'     Then Result := eRuleObject
    Else If N = 'rule'           Then Result := eRuleObject
    Else If N = 'dimensionobject' Then Result := eDimensionObject
    Else If N = 'dimension'      Then Result := eDimensionObject
    { THE RATSNEST WAS UNREADABLE. pcb_get_unrouted_nets counts its lines  }
    { per net and nothing could say which two points a line joins, so an   }
    { unrouted count that disagreed with the layout engine's could not be  }
    { followed to the pads concerned.                                      }
    Else If N = 'connectionobject' Then Result := eConnectionObject
    Else If N = 'connection'     Then Result := eConnectionObject
    Else If N = 'ratsnest'       Then Result := eConnectionObject
    { A FREE 3D BODY WAS UNREACHABLE. pcb_place_3d_body could put one on
      a board and nothing could then find it, move it or take it off
      again, because this vocabulary is what obj_query, obj_modify and
      obj_delete resolve a type name through. Placement without removal
      is a worse tool than no placement at all: a body in the wrong spot
      had to be cleaned up in the editor by hand. }
    Else If N = 'componentbodyobject' Then Result := eComponentBodyObject
    Else If N = 'componentbody' Then Result := eComponentBodyObject
    Else If N = 'body'           Then Result := eComponentBodyObject
    Else If N = '3dbody'         Then Result := eComponentBodyObject
    { A plane's net lives on its split-plane regions as well as on the   }
    { layer; nothing could read them to see which net a plane carries.   }
    Else If N = 'splitplaneobject' Then Result := eSplitPlaneObject
    Else If N = 'splitplane'     Then Result := eSplitPlaneObject
    { An embedded board array (pcb_place_embedded_board): read, change and }
    { remove it like any other board object (#503). The name starts with  }
    { an e of its own, which NormalizeTypeName drops like the Altium e: the }
    { bare spellings arrive as mbeddedboard (the ellipse trap, #76).       }
    Else If N = 'embeddedboardobject' Then Result := eEmbeddedBoardObject
    Else If N = 'embeddedboard'  Then Result := eEmbeddedBoardObject
    Else If N = 'mbeddedboardobject' Then Result := eEmbeddedBoardObject
    Else If N = 'mbeddedboard'   Then Result := eEmbeddedBoardObject;
End;

Function ObjectIDToObjectName(Id : Integer) : String;
Begin
    If Id = eTrackObject             Then Result := 'track'
    Else If Id = ePadObject          Then Result := 'pad'
    Else If Id = eViaObject          Then Result := 'via'
    Else If Id = eComponentObject    Then Result := 'component'
    Else If Id = eArcObject          Then Result := 'arc'
    Else If Id = eFillObject         Then Result := 'fill'
    Else If Id = eComponentBodyObject Then Result := 'component_body'
    Else If Id = eTextObject         Then Result := 'text'
    Else If Id = ePolyObject         Then Result := 'polygon'
    Else If Id = eRegionObject       Then Result := 'region'
    Else If Id = eRuleObject         Then Result := 'rule'
    Else If Id = eDimensionObject    Then Result := 'dimension'
    Else If Id = eConnectionObject   Then Result := 'connection'
    Else If Id = eSplitPlaneObject   Then Result := 'split_plane'
    Else If Id = eEmbeddedBoardObject Then Result := 'embedded_board'
    Else Result := 'objectid_' + IntToStr(Id);
End;

Function MechKindToString(K : Integer) : String;
Begin
    Case K Of
        0  : Result := 'Not Set';
        1  : Result := 'Assembly Top';
        2  : Result := 'Assembly Bottom';
        3  : Result := 'Assembly Notes';
        4  : Result := 'Board';
        5  : Result := 'Coating Top';
        6  : Result := 'Coating Bottom';
        7  : Result := 'Component Center Top';
        8  : Result := 'Component Center Bottom';
        9  : Result := 'Component Outline Top';
        10 : Result := 'Component Outline Bottom';
        11 : Result := 'Courtyard Top';
        12 : Result := 'Courtyard Bottom';
        13 : Result := 'Designator Top';
        14 : Result := 'Designator Bottom';
        15 : Result := 'Dimensions';
        16 : Result := 'Dimensions Top';
        17 : Result := 'Dimensions Bottom';
        18 : Result := 'Fab Notes';
        19 : Result := 'Glue Points Top';
        20 : Result := 'Glue Points Bottom';
        21 : Result := 'Gold Plating Top';
        22 : Result := 'Gold Plating Bottom';
        23 : Result := 'Value Top';
        24 : Result := 'Value Bottom';
        25 : Result := 'V Cut';
        26 : Result := '3D Body Top';
        27 : Result := '3D Body Bottom';
        28 : Result := 'Route Tool Path';
        29 : Result := 'Sheet';
        30 : Result := 'Board Shape';
        37 : Result := 'Tenting Top';
        38 : Result := 'Tenting Bottom';
        39 : Result := 'Covering Top';
        40 : Result := 'Covering Bottom';
        41 : Result := 'Plugging Top';
        42 : Result := 'Plugging Bottom';
        43 : Result := 'Filling';
        44 : Result := 'Capping';
    Else
        Result := 'Unknown';
    End;
End;

Function ReadMechKind(LayerObj : IPCB_LayerObject_V7) : Integer;
Begin
    Result := -1;
    If LayerObj = Nil Then Exit;
    Try
        Result := LayerObj.Kind;
    Except
        Result := -1;
    End;
End;

Function MechLayerIdBase(Dummy : Integer): Integer;
Begin
    Result := 16908288;
End;

Function ParseMechLayerNumber(S : String) : Integer;
Var
    T : String;
    I, Value : Integer;
Begin
    Result := -1;
    T := UpperCase(Trim(S));
    If T = '' Then Exit;

    T := StringReplace(T, ' ', '', MkSet(rfReplaceAll));
    If Copy(T, 1, 10) = 'MECHANICAL' Then
        T := Copy(T, 11, Length(T))
    Else If Copy(T, 1, 4) = 'MECH' Then
        T := Copy(T, 5, Length(T));

    If Not IsIntStr(T) Then Exit;
    Value := StrToIntDef(T, -1);
    If Value < 0 Then Exit;

    { A raw layer id, as stored in the file. }
    If Value > 1024 Then
    Begin
        If (Value > MechLayerIdBase(0)) And (Value <= MechLayerIdBase(0) + 1024) Then
            Result := Value - MechLayerIdBase(0);
        Exit;
    End;

    If (Value >= 1) And (Value <= 1024) Then Result := Value;
End;

Function MechLayerFromNumber(N : Integer) : TLayer;
Begin
    Result := eNoLayer;
    If (N < 1) Or (N > 1024) Then Exit;
    If N <= 16 Then
    Begin
        Result := GetLayerFromString('Mechanical' + IntToStr(N));
        Exit;
    End;
    Try
        Result := LayerUtils.MechanicalLayer(N);
    Except
        Result := eNoLayer;
    End;
End;

Function NormalizeLayerName(S : String) : String;
Begin
    Result := UpperCase(StripChar(Trim(S), ' '));
End;

Function CanonicalLayerByName(Wanted : String) : TLayer;
Var
    I : Integer;
Begin
    Result := eNoLayer;
    If (Wanted = '') Or (Wanted = 'UNKNOWN') Then Exit;
    For I := 1 To 80 Do
        If UpperCase(GetLayerString(I)) = Wanted Then
        Begin
            Result := I;
            Exit;
        End;
End;

Function ResolveLayerIdInStack(LayerStack : IPCB_LayerStack_V7; LayerName : String) : TLayer;
Var
    Obj : IPCB_LayerObject_V7;
    Stripped, Wanted, ThisName : String;
    Candidate, Lyr, Hit : TLayer;
    MechNum, MechN : Integer;
Begin
    Result := eNoLayer;
    Stripped := StripChar(Trim(LayerName), ' ');
    If Stripped = '' Then Exit;
    Wanted := UpperCase(Stripped);

    Candidate := GetLayerFromString(Stripped);
    If UpperCase(GetLayerString(Candidate)) = Wanted Then
    Begin
        Result := Candidate;
        Exit;
    End;
    Candidate := CanonicalLayerByName(Wanted);
    If Candidate <> eNoLayer Then
    Begin
        Result := Candidate;
        Exit;
    End;

    If Copy(Wanted, 1, 4) = 'MECH' Then
    Begin
        MechNum := ParseMechLayerNumber(Stripped);
        If MechNum > 0 Then
        Begin
            Result := MechLayerFromNumber(MechNum);
            If Result <> eNoLayer Then Exit;
        End;
    End;

    If LayerStack <> Nil Then
    Begin
        Obj := Nil;
        Try Obj := LayerStack.FirstLayer; Except Obj := Nil; End;
        While Obj <> Nil Do
        Begin
            ThisName := '';
            Try ThisName := Obj.Name; Except ThisName := ''; End;
            If NormalizeLayerName(ThisName) = Wanted Then
            Begin
                Hit := eNoLayer;
                Try Hit := Obj.LayerID; Except Hit := eNoLayer; End;
                If Hit <> eNoLayer Then
                Begin
                    Result := Hit;
                    Exit;
                End;
            End;
            Try Obj := LayerStack.NextLayer(Obj); Except Obj := Nil; End;
        End;

        { Every mechanical layer, not just the first 16: a user name on }
        { Mechanical17 or up resolved to nothing.                      }
        For MechN := 1 To 1024 Do
        Begin
            Lyr := MechLayerFromNumber(MechN);
            If Lyr = eNoLayer Then Break;
            Obj := Nil;
            Try Obj := LayerStack.LayerObject_V7[Lyr]; Except Obj := Nil; End;
            If Obj <> Nil Then
            Begin
                ThisName := '';
                Try ThisName := Obj.Name; Except ThisName := ''; End;
                If NormalizeLayerName(ThisName) = Wanted Then
                Begin
                    Result := Lyr;
                    Exit;
                End;
            End;
        End;
    End;
End;

Function ResolveLayerId(Board : IPCB_Board; LayerName : String) : TLayer;
Var
    LayerStack : IPCB_LayerStack_V7;
Begin
    LayerStack := Nil;
    If Board <> Nil Then
    Begin
        Try LayerStack := Board.LayerStack_V7; Except LayerStack := Nil; End;
    End;
    Result := ResolveLayerIdInStack(LayerStack, LayerName);
End;

Function CachedLayerAt(Cache : String; Key : String) : Integer;
Var
    P, Q : Integer;
    Tail : String;
Begin
    Result := -1;
    P := Pos(Chr(1) + Key + Chr(2), Cache);
    If P = 0 Then Exit;
    Tail := Copy(Cache, P + Length(Key) + 2, Length(Cache));
    Q := Pos(Chr(1), Tail);
    Result := StrToIntDef(Copy(Tail, 1, Q - 1), 0);
End;

Function ResolveLayerIdCached(Board : IPCB_Board; LayerName : String;
    Var Cache : String) : TLayer;
Var
    Key : String;
    Hit : Integer;
Begin
    Hit := CachedLayerAt(Cache, LayerName);
    If Hit >= 0 Then
    Begin
        Result := Hit;
        Exit;
    End;
    Key := NormalizeLayerName(LayerName);
    Hit := CachedLayerAt(Cache, Key);
    If Hit >= 0 Then Result := Hit
    Else
    Begin
        Result := ResolveLayerId(Board, LayerName);
        Cache := Cache + Chr(1) + Key + Chr(2) + IntToStr(Result) + Chr(1);
    End;
    If LayerName <> Key Then
        Cache := Cache + Chr(1) + LayerName + Chr(2) + IntToStr(Result) + Chr(1);
End;

Procedure ReindexBoardObject(Board : IPCB_Board; Obj : IPCB_Primitive);
Begin
    If (Board = Nil) Or (Obj = Nil) Then Exit;
    Try
        Board.RemovePCBObject(Obj);
        Board.AddPCBObject(Obj);
    Except NoteWriteFailed('re-index an object on the board'); End;
End;

Function BoardIndexFinds(Board : IPCB_Board; Obj : IPCB_Primitive;
    X, Y : TCoord) : Boolean;
Var
    Spatial : IPCB_SpatialIterator;
    Other : IPCB_Primitive;
    Key : String;
    Found : Boolean;
Begin
    Found := False;
    Key := IntToStr(Obj.I_ObjectAddress);
    Spatial := Board.SpatialIterator_Create;
    Try
        Spatial.AddFilter_ObjectSet(MkSet(Obj.ObjectId));
        Spatial.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Spatial.AddFilter_Area(X - 10, Y - 10, X + 10, Y + 10);
        Other := Spatial.FirstPCBObject;
        While (Other <> Nil) And Not Found Do
        Begin
            If IntToStr(Other.I_ObjectAddress) = Key Then Found := True
            Else Other := Spatial.NextPCBObject;
        End;
    Finally
        Board.SpatialIterator_Destroy(Spatial);
    End;
    Result := Found;
End;

Function BoardIndexState(Board : IPCB_Board; Obj : IPCB_Primitive) : Integer;
Var
    BR : TCoordRect;
    State : Integer;
Begin
    State := 0;
    If (Board <> Nil) And (Obj <> Nil) Then
    Begin
        BR := Obj.BoundingRectangle;
        If BoardIndexFinds(Board, Obj, (BR.Left + BR.Right) Div 2,
            (BR.Bottom + BR.Top) Div 2) Then State := 1;
        If BoardIndexFinds(Board, Obj, BR.Left, BR.Bottom) Then
            If BoardIndexFinds(Board, Obj, BR.Right, BR.Top) Then
                State := State + 2;
    End;
    Result := State;
End;

Function EnsureIndexed(Board : IPCB_Board; Obj : IPCB_Primitive;
    Before : Integer) : Integer;
Var
    After : Integer;
Begin
    Result := 0;
    If (Board = Nil) Or (Obj = Nil) Then Exit;
    After := BoardIndexState(Board, Obj);
    If (After And Before) = Before Then Exit;
    Result := 2;
    If Obj.InComponent Or Obj.InPolygon Or Obj.InDimension Then Exit;
    If (Obj.ObjectId = eComponentObject) Or (Obj.ObjectId = ePolyObject)
        Or (Obj.ObjectId = eDimensionObject) Then Exit;
    ReindexBoardObject(Board, Obj);
    After := BoardIndexState(Board, Obj);
    If (After And Before) = Before Then Result := 1
    Else Result := 3;
End;

Function PcbSelectFilterOff(Board : IPCB_Board) : Boolean;
Begin
    Result := False;
    If Board = Nil Then Exit;
    Try Result := Board.SelectedObjects_FilterDisabled; Except Result := False; End;
    Try Board.SelectedObjects_FilterDisabled := True; Except NoteWriteFailed('turn the selection filter off (a selection may miss objects)'); End;
End;

Procedure PcbSelectFilterRestore(Board : IPCB_Board; Was : Boolean);
Begin
    If Board = Nil Then Exit;
    Try Board.SelectedObjects_FilterDisabled := Was; Except NoteWriteFailed('restore the selection filter'); End;
End;

Function BoardLayerNamesHint(Board : IPCB_Board) : String;
Var
    LayerStack : IPCB_LayerStack_V7;
    Obj : IPCB_LayerObject_V7;
    Names, ThisName : String;
    Lyr : TLayer;
    Count, Num : Integer;
    Enabled : Boolean;
Begin
    Names := '';
    Count := 0;
    LayerStack := Nil;
    If Board <> Nil Then
    Begin
        Try LayerStack := Board.LayerStack_V7; Except LayerStack := Nil; End;
    End;

    If LayerStack <> Nil Then
    Begin
        Obj := Nil;
        Try Obj := LayerStack.FirstLayer; Except Obj := Nil; End;
        While (Obj <> Nil) And (Count < 64) Do
        Begin
            ThisName := '';
            Try ThisName := Obj.Name; Except ThisName := ''; End;
            If ThisName <> '' Then
            Begin
                If Names <> '' Then Names := Names + ', ';
                Names := Names + ThisName;
                Inc(Count);
            End;
            Try Obj := LayerStack.NextLayer(Obj); Except Obj := Nil; End;
        End;

        { Mechanical1 to 16 as before; past 16 only the enabled ones, as a    }
        { board can hold up to 1024 and a layer used there was left out.     }
        For Num := 1 To 1024 Do
        Begin
            If Count >= 64 Then Break;
            Lyr := MechLayerFromNumber(Num);
            If Lyr <> eNoLayer Then
            Begin
                Obj := Nil;
                Try Obj := LayerStack.LayerObject_V7[Lyr]; Except Obj := Nil; End;
                Enabled := Num <= 16;
                If (Obj <> Nil) And Not Enabled Then
                Begin
                    Try Enabled := Obj.MechanicalLayerEnabled; Except Enabled := False; End;
                End;
                If (Obj <> Nil) And Enabled Then
                Begin
                    ThisName := '';
                    Try ThisName := Obj.Name; Except ThisName := ''; End;
                    If ThisName <> '' Then
                    Begin
                        If Names <> '' Then Names := Names + ', ';
                        Names := Names + ThisName;
                        Inc(Count);
                    End;
                End;
            End;
        End;
    End;

    If Names = '' Then
        Result := 'Valid names are canonical tokens such as TopLayer, '
            + 'BottomLayer, MidLayer1, InternalPlane1, TopOverlay, TopPaste, '
            + 'TopSolder, MultiLayer, KeepOutLayer, Mechanical1.'
    Else
        Result := 'Layers on this board: ' + Names
            + '. Canonical tokens are also accepted (TopLayer, MidLayer1, '
            + 'InternalPlane1, TopOverlay, TopPaste, TopSolder, MultiLayer, '
            + 'KeepOutLayer, Mechanical1 and up).';
End;

Procedure ResetPropertyDiag(Dummy : Integer);
Begin
    _PropertyDiagStr := '';
    _DeleteFaultStr := '';
    _DeleteKeptStr := '';
    _SchWritesLanded := 0;
End;

Procedure NotePropertyDiag(Kind : String; PropName : String);
{ Dedup so a 50-row modify with one bad prop name records it once, not 50x. }
Var
    Entry : String;
Begin
    Entry := Kind + ':' + PropName;
    { Bracket the buffer with '|' on both sides so a Pos check finds an      }
    { exact record (and not e.g. "unknown:Foo" matching inside "...Foobar"). }
    If Pos('|' + Entry + '|', '|' + _PropertyDiagStr + '|') > 0 Then Exit;
    If _PropertyDiagStr = '' Then
        _PropertyDiagStr := Entry
    Else
        _PropertyDiagStr := _PropertyDiagStr + '|' + Entry;
End;

Function ComponentKindName(Kind : Integer) : String;
Begin
    Result := '';
    If Kind = eComponentKind_Standard Then Result := 'standard'
    Else If Kind = eComponentKind_Mechanical Then Result := 'mechanical'
    Else If Kind = eComponentKind_Graphical Then Result := 'graphical'
    Else If Kind = eComponentKind_NetTie_BOM Then Result := 'net_tie_bom'
    Else If Kind = eComponentKind_NetTie_NoBOM Then Result := 'net_tie_no_bom'
    Else If Kind = eComponentKind_Standard_NoBOM Then Result := 'standard_no_bom'
    Else If Kind = eComponentKind_Jumper Then Result := 'jumper';
End;
