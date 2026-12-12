{ SPDX-License-Identifier: Apache-2.0 }
{ Copyright (c) 2026 George Saliba <george.saliba@salitronic.com>                                      }
{ Modified by eda-ai-agent contributors for the Altium-only bridge. }

Function UnsetTolerance(Dummy : Integer) : Integer;
Var
    Half : Integer;
Begin
    Half := 1073741823;
    Result := Half + Half + 1;
End;

Function ExtraPCBPropertyOwner(PropName : String) : Integer;
Begin
    Result := 0;
    If (PropName = 'HolePositiveTolerance') Or (PropName = 'HoleNegativeTolerance') Or
       (PropName = 'PasteMaskExpansionMode') Or (PropName = 'SolderMaskExpansionMode') Or
       (PropName = 'PasteMaskUsePercent') Or (PropName = 'PasteMaskPercent') Or
       (PropName = 'PasteMaskEnabled') Then Result := 1
    Else If PropName = 'IsCounterHole' Then Result := 2
    Else If (PropName = 'BarCodeKind') Or (PropName = 'BarCodeRenderMode') Or
            (PropName = 'BarCodeFullWidth') Or (PropName = 'BarCodeFullHeight') Or
            (PropName = 'BarCodeXMargin') Or (PropName = 'BarCodeYMargin') Or
            (PropName = 'BarCodeMinWidth') Or (PropName = 'BarCodeInverted') Or
            (PropName = 'BarCodeShowText') Or (PropName = 'BarCodeFontName') Or
            (PropName = 'Multiline') Or (PropName = 'MultilineTextWidth') Or
            (PropName = 'MultilineTextHeight') Or
            (PropName = 'MultilineTextAutoPosition') Or
            (PropName = 'Inverted') Or (PropName = 'UseInvertedRectangle') Or
            (PropName = 'InvertedTTTextBorder') Or
            (PropName = 'TTFInvertedTextJustify') Or
            (PropName = 'TTFOffsetFromInvertedRect') Or
            (PropName = 'ConvertedString') Or (PropName = 'UnderlyingString') Or
            (PropName = 'BorderSpaceType') Or
            (PropName = 'FontName') Or (PropName = 'TextKind') Or
            (PropName = 'FontID') Or (PropName = 'Bold') Or
            (PropName = 'Italic') Or (PropName = 'InvRectWidth') Or
            (PropName = 'InvRectHeight') Then Result := 3
    Else If (PropName = 'TextHeight') Or (PropName = 'TextWidth') Or
            (PropName = 'TextLineWidth') Or (PropName = 'TextGap') Or
            (PropName = 'TextPosition') Or (PropName = 'TextDimensionUnit') Or
            (PropName = 'TextPrecision') Or (PropName = 'TextFormat') Or
            (PropName = 'TextPrefix') Or (PropName = 'TextSuffix') Or
            (PropName = 'ArrowSize') Or (PropName = 'ArrowLineWidth') Or
            (PropName = 'ArrowLength') Or (PropName = 'ArrowPosition') Or
            (PropName = 'ExtensionOffset') Or (PropName = 'ExtensionLineWidth') Or
            (PropName = 'ExtensionPickGap') Then Result := 4
    Else If (PropName = 'PolygonType') Or (PropName = 'BorderWidth') Or
            (PropName = 'AvoidObsticles') Or (PropName = 'ClipAcuteCorners') Or
            (PropName = 'MitreCorners') Or (PropName = 'IgnoreViolations') Or
            (PropName = 'ArcPourMode') Or (PropName = 'DrawRemovedNecks') Or
            (PropName = 'DrawRemovedIslands') Or (PropName = 'DrawDeadCopper') Or
            (PropName = 'ExpandOutline') Or (PropName = 'AutoGenerateName') Then Result := 5
    Else If (PropName = 'EnablePinSwapping') Or (PropName = 'EnablePartSwapping') Or
            (PropName = 'IsBGA') Or (PropName = 'LockStrings') Or
            (PropName = 'PrimitiveLock') Or
            (PropName = 'NameAutoPosition') Or (PropName = 'CommentAutoPosition') Or
            (PropName = 'FootprintDescription') Or (PropName = 'DefaultPCB3DModel') Or
            (PropName = 'PackageSpecificHash') Or (PropName = 'SourceDescription') Or
            (PropName = 'JumpersVisible') Or (PropName = 'ChannelOffset') Or
            (PropName = 'GroupNum') Or (PropName = 'FlippedOnLayer') Or
            (PropName = 'NameOn') Or (PropName = 'CommentOn') Then Result := 6
    Else If (PropName = 'JumperID') Or (PropName = 'SwapID_Pad') Or
            (PropName = 'SwapID_Part') Or (PropName = 'SwappedPadName') Or
            (PropName = 'OwnerPart_ID') Or (PropName = 'DrillType') Or
            (PropName = 'IsVirtualPin') Then Result := 7
    Else If (PropName = 'OverrideColor') Or (PropName = 'Texture') Or
            (PropName = 'TextureRotation') Then Result := 8
    Else If (PropName = 'IsPreRoute') Or (PropName = 'UserRouted') Then Result := 9
    { The own fields of an embedded board array, the ones pcb_place_embedded_board }
    { writes. RowSpacing / ColSpacing are the PITCH, cell to cell (#503).    }
    Else If (PropName = 'DocumentPath') Or (PropName = 'RowCount') Or
            (PropName = 'ColCount') Or (PropName = 'RowSpacing') Or
            (PropName = 'ColSpacing') Then Result := 10;
End;

Function ExtraPCBPropertyFits(Oid : Integer; PropName : String) : Boolean;
Var
    Owner : Integer;
Begin
    Owner := ExtraPCBPropertyOwner(PropName);
    Result := ((Owner = 1) And ((Oid = ePadObject) Or (Oid = eViaObject)))
        Or ((Owner = 2) And (Oid = eViaObject))
        Or ((Owner = 3) And (Oid = eTextObject))
        Or ((Owner = 4) And (Oid = eDimensionObject))
        Or ((Owner = 5) And (Oid = ePolyObject))
        Or ((Owner = 6) And (Oid = eComponentObject))
        Or ((Owner = 7) And (Oid = ePadObject))
        Or ((Owner = 8) And (Oid = eComponentBodyObject))
        Or ((Owner = 9) And ((Oid = eTrackObject) Or (Oid = eArcObject) Or (Oid = eViaObject)))
        Or ((Owner = 10) And (Oid = eEmbeddedBoardObject));
End;

Function PCBGetExtra(Obj : IPCB_Primitive; PropName : String) : String;
Var
    Pad : IPCB_Pad;
    Via : IPCB_Via;
    Txt : IPCB_Text;
    Dim : IPCB_Dimension;
    Poly : IPCB_Polygon;
    Comp : IPCB_Component;
    Body : IPCB_ComponentBody;
    Emb : IPCB_EmbeddedBoard;
    Oid, Tol : Integer;
Begin
    Result := '';
    Oid := Obj.ObjectId;
    If Not ExtraPCBPropertyFits(Oid, PropName) Then Exit;
    If ExtraPCBPropertyOwner(PropName) = 10 Then
    Begin
        Emb := Obj;
        If PropName = 'DocumentPath' Then Result := Emb.DocumentPath
        Else If PropName = 'RowCount' Then Result := IntToStr(Emb.RowCount)
        Else If PropName = 'ColCount' Then Result := IntToStr(Emb.ColCount)
        Else If PropName = 'RowSpacing' Then Result := FloatToJsonStr(CoordToMilsF(Emb.RowSpacing))
        Else Result := FloatToJsonStr(CoordToMilsF(Emb.ColSpacing));
        Exit;
    End;
    If ExtraPCBPropertyOwner(PropName) = 9 Then
    Begin
        If PropName = 'IsPreRoute' Then Result := BoolToJsonStr(Obj.IsPreRoute)
        Else Result := BoolToJsonStr(Obj.UserRouted);
        Exit;
    End;
    If (PropName = 'PasteMaskExpansionMode') Or (PropName = 'SolderMaskExpansionMode') Or
       (PropName = 'PasteMaskUsePercent') Or (PropName = 'PasteMaskPercent') Or
       (PropName = 'PasteMaskEnabled') Then
    Begin
        If Oid = ePadObject Then
        Begin
            Pad := Obj;
            If PropName = 'PasteMaskExpansionMode' Then Result := IntToStr(Pad.PasteMaskExpansionMode)
            Else If PropName = 'SolderMaskExpansionMode' Then Result := IntToStr(Pad.SolderMaskExpansionMode)
            Else If PropName = 'PasteMaskUsePercent' Then Result := BoolToJsonStr(Pad.PasteMaskUsePercent)
            Else If PropName = 'PasteMaskPercent' Then Result := FloatToJsonStr(Pad.PasteMaskPercent)
            Else Result := BoolToJsonStr(Pad.PasteMaskEnabled);
        End
        Else
        Begin
            Via := Obj;
            If PropName = 'PasteMaskExpansionMode' Then Result := IntToStr(Via.PasteMaskExpansionMode)
            Else If PropName = 'SolderMaskExpansionMode' Then Result := IntToStr(Via.SolderMaskExpansionMode)
            Else If PropName = 'PasteMaskUsePercent' Then Result := BoolToJsonStr(Via.PasteMaskUsePercent)
            Else If PropName = 'PasteMaskPercent' Then Result := FloatToJsonStr(Via.PasteMaskPercent)
            Else Result := BoolToJsonStr(Via.PasteMaskEnabled);
        End;
        Exit;
    End;
    If (PropName = 'HolePositiveTolerance') Or (PropName = 'HoleNegativeTolerance') Then
    Begin
        If Oid = ePadObject Then
        Begin
            Pad := Obj;
            If PropName = 'HolePositiveTolerance' Then Tol := Pad.HolePositiveTolerance
            Else Tol := Pad.HoleNegativeTolerance;
        End
        Else
        Begin
            Via := Obj;
            If PropName = 'HolePositiveTolerance' Then Tol := Via.HolePositiveTolerance
            Else Tol := Via.HoleNegativeTolerance;
        End;
        If Tol = UnsetTolerance(0) Then Result := 'unset'
        Else Result := FloatToJsonStr(CoordToMilsF(Tol));
    End
    Else If PropName = 'IsCounterHole' Then
    Begin
        Via := Obj;
        Result := BoolToJsonStr(Via.IsCounterHole);
    End
    Else If Oid = eTextObject Then
    Begin
        Txt := Obj;
        If PropName = 'BarCodeKind' Then Result := IntToStr(Txt.BarCodeKind)
        Else If PropName = 'BarCodeRenderMode' Then Result := IntToStr(Txt.BarCodeRenderMode)
        Else If PropName = 'BarCodeFullWidth' Then Result := FloatToJsonStr(CoordToMilsF(Txt.BarCodeFullWidth))
        Else If PropName = 'BarCodeFullHeight' Then Result := FloatToJsonStr(CoordToMilsF(Txt.BarCodeFullHeight))
        Else If PropName = 'BarCodeXMargin' Then Result := FloatToJsonStr(CoordToMilsF(Txt.BarCodeXMargin))
        Else If PropName = 'BarCodeYMargin' Then Result := FloatToJsonStr(CoordToMilsF(Txt.BarCodeYMargin))
        Else If PropName = 'BarCodeMinWidth' Then Result := FloatToJsonStr(CoordToMilsF(Txt.BarCodeMinWidth))
        Else If PropName = 'BarCodeInverted' Then Result := BoolToJsonStr(Txt.BarCodeInverted)
        Else If PropName = 'BarCodeShowText' Then Result := BoolToJsonStr(Txt.BarCodeShowText)
        Else If PropName = 'BarCodeFontName' Then Result := Txt.BarCodeFontName
        Else If PropName = 'Multiline' Then Result := BoolToJsonStr(Txt.Multiline)
        Else If PropName = 'MultilineTextWidth' Then Result := FloatToJsonStr(CoordToMilsF(Txt.MultilineTextWidth))
        Else If PropName = 'MultilineTextHeight' Then Result := FloatToJsonStr(CoordToMilsF(Txt.MultilineTextHeight))
        Else If PropName = 'MultilineTextAutoPosition' Then Result := IntToStr(Txt.MultilineTextAutoPosition)
        Else If PropName = 'Inverted' Then Result := BoolToJsonStr(Txt.Inverted)
        Else If PropName = 'UseInvertedRectangle' Then Result := BoolToJsonStr(Txt.UseInvertedRectangle)
        Else If PropName = 'InvertedTTTextBorder' Then Result := FloatToJsonStr(CoordToMilsF(Txt.InvertedTTTextBorder))
        Else If PropName = 'TTFInvertedTextJustify' Then Result := IntToStr(Txt.TTFInvertedTextJustify)
        Else If PropName = 'TTFOffsetFromInvertedRect' Then Result := FloatToJsonStr(CoordToMilsF(Txt.TTFOffsetFromInvertedRect))
        Else If PropName = 'ConvertedString' Then Result := Txt.ConvertedString
        Else If PropName = 'UnderlyingString' Then Result := Txt.UnderlyingString
        Else If PropName = 'BorderSpaceType' Then Result := IntToStr(Txt.BorderSpaceType)
        Else If PropName = 'FontName' Then Result := Txt.FontName
        Else If PropName = 'TextKind' Then Result := IntToStr(Txt.TextKind)
        Else If PropName = 'FontID' Then Result := IntToStr(Txt.FontID)
        Else If PropName = 'Bold' Then Result := BoolToJsonStr(Txt.Bold)
        Else If PropName = 'Italic' Then Result := BoolToJsonStr(Txt.Italic)
        Else If PropName = 'InvRectWidth' Then Result := FloatToJsonStr(CoordToMilsF(Txt.InvRectWidth))
        Else If PropName = 'InvRectHeight' Then Result := FloatToJsonStr(CoordToMilsF(Txt.InvRectHeight));
    End
    Else If Oid = eDimensionObject Then
    Begin
        Dim := Obj;
        If PropName = 'TextHeight' Then Result := FloatToJsonStr(CoordToMilsF(Dim.TextHeight))
        Else If PropName = 'TextWidth' Then Result := FloatToJsonStr(CoordToMilsF(Dim.TextWidth))
        Else If PropName = 'TextLineWidth' Then Result := FloatToJsonStr(CoordToMilsF(Dim.TextLineWidth))
        Else If PropName = 'TextGap' Then Result := FloatToJsonStr(CoordToMilsF(Dim.TextGap))
        Else If PropName = 'TextPosition' Then Result := IntToStr(Dim.TextPosition)
        Else If PropName = 'TextDimensionUnit' Then Result := IntToStr(Dim.TextDimensionUnit)
        Else If PropName = 'TextPrecision' Then Result := IntToStr(Dim.TextPrecision)
        Else If PropName = 'TextFormat' Then Result := Dim.TextFormat
        Else If PropName = 'TextPrefix' Then Result := Dim.TextPrefix
        Else If PropName = 'TextSuffix' Then Result := Dim.TextSuffix
        Else If PropName = 'ArrowSize' Then Result := FloatToJsonStr(CoordToMilsF(Dim.ArrowSize))
        Else If PropName = 'ArrowLineWidth' Then Result := FloatToJsonStr(CoordToMilsF(Dim.ArrowLineWidth))
        Else If PropName = 'ArrowLength' Then Result := FloatToJsonStr(CoordToMilsF(Dim.ArrowLength))
        Else If PropName = 'ArrowPosition' Then Result := IntToStr(Dim.ArrowPosition)
        Else If PropName = 'ExtensionOffset' Then Result := FloatToJsonStr(CoordToMilsF(Dim.ExtensionOffset))
        Else If PropName = 'ExtensionLineWidth' Then Result := FloatToJsonStr(CoordToMilsF(Dim.ExtensionLineWidth))
        Else If PropName = 'ExtensionPickGap' Then Result := FloatToJsonStr(CoordToMilsF(Dim.ExtensionPickGap));
    End
    Else If Oid = ePolyObject Then
    Begin
        Poly := Obj;
        If PropName = 'PolygonType' Then Result := IntToStr(Poly.PolygonType)
        Else If PropName = 'BorderWidth' Then Result := FloatToJsonStr(CoordToMilsF(Poly.BorderWidth))
        Else If PropName = 'AvoidObsticles' Then Result := BoolToJsonStr(Poly.AvoidObsticles)
        Else If PropName = 'ClipAcuteCorners' Then Result := BoolToJsonStr(Poly.ClipAcuteCorners)
        Else If PropName = 'MitreCorners' Then Result := BoolToJsonStr(Poly.MitreCorners)
        Else If PropName = 'IgnoreViolations' Then Result := BoolToJsonStr(Poly.IgnoreViolations)
        Else If PropName = 'ArcPourMode' Then Result := BoolToJsonStr(Poly.ArcPourMode)
        Else If PropName = 'DrawRemovedNecks' Then Result := BoolToJsonStr(Poly.DrawRemovedNecks)
        Else If PropName = 'DrawRemovedIslands' Then Result := BoolToJsonStr(Poly.DrawRemovedIslands)
        Else If PropName = 'DrawDeadCopper' Then Result := BoolToJsonStr(Poly.DrawDeadCopper)
        Else If PropName = 'ExpandOutline' Then Result := BoolToJsonStr(Poly.ExpandOutline)
        Else If PropName = 'AutoGenerateName' Then Result := BoolToJsonStr(Poly.AutoGenerateName);
    End
    Else If Oid = eComponentObject Then
    Begin
        Comp := Obj;
        If PropName = 'EnablePinSwapping' Then Result := BoolToJsonStr(Comp.EnablePinSwapping)
        Else If PropName = 'EnablePartSwapping' Then Result := BoolToJsonStr(Comp.EnablePartSwapping)
        Else If PropName = 'IsBGA' Then Result := BoolToJsonStr(Comp.IsBGA)
        Else If PropName = 'LockStrings' Then Result := BoolToJsonStr(Comp.LockStrings)
        Else If PropName = 'NameOn' Then Result := BoolToJsonStr(Comp.NameOn)
        Else If PropName = 'CommentOn' Then Result := BoolToJsonStr(Comp.CommentOn)
        Else If PropName = 'PrimitiveLock' Then Result := BoolToJsonStr(Comp.PrimitiveLock)
        Else If PropName = 'NameAutoPosition' Then Result := IntToStr(Comp.NameAutoPosition)
        Else If PropName = 'CommentAutoPosition' Then Result := IntToStr(Comp.CommentAutoPosition)
        Else If PropName = 'FootprintDescription' Then Result := Comp.FootprintDescription
        Else If PropName = 'DefaultPCB3DModel' Then Result := Comp.DefaultPCB3DModel
        Else If PropName = 'PackageSpecificHash' Then Result := Comp.PackageSpecificHash
        Else If PropName = 'SourceDescription' Then Result := Comp.SourceDescription
        Else If PropName = 'JumpersVisible' Then Result := BoolToJsonStr(Comp.JumpersVisible)
        Else If PropName = 'ChannelOffset' Then Result := IntToStr(Comp.ChannelOffset)
        Else If PropName = 'GroupNum' Then Result := IntToStr(Comp.GroupNum)
        Else If PropName = 'FlippedOnLayer' Then Result := BoolToJsonStr(Comp.FlippedOnLayer);
    End
    Else If ExtraPCBPropertyOwner(PropName) = 7 Then
    Begin
        Pad := Obj;
        If PropName = 'JumperID' Then Result := IntToStr(Pad.JumperID)
        Else If PropName = 'SwapID_Pad' Then Result := Pad.SwapID_Pad
        Else If PropName = 'SwapID_Part' Then Result := Pad.SwapID_Part
        Else If PropName = 'SwappedPadName' Then Result := Pad.SwappedPadName
        Else If PropName = 'OwnerPart_ID' Then Result := IntToStr(Pad.OwnerPart_ID)
        Else If PropName = 'DrillType' Then Result := IntToStr(Pad.DrillType)
        Else If PropName = 'IsVirtualPin' Then Result := BoolToJsonStr(Pad.IsVirtualPin);
    End
    Else If ExtraPCBPropertyOwner(PropName) = 8 Then
    Begin
        Body := Obj;
        If PropName = 'OverrideColor' Then Result := BoolToJsonStr(Body.OverrideColor)
        Else If PropName = 'Texture' Then Result := Body.Texture
        Else If PropName = 'TextureRotation' Then Result := FloatToJsonStr(Body.TextureRotation);
    End;
End;

Function PCBPrimitivePos(Obj : IPCB_Primitive; WantY : Boolean;
                         Var Found : Boolean) : Integer;
Var
    Oid   : Integer;
    Pad   : IPCB_Pad;
    Via   : IPCB_Via;
    Comp  : IPCB_Component;
    Txt   : IPCB_Text;
    Arc   : IPCB_Arc;
    Fill  : IPCB_Fill;
    Body  : IPCB_ComponentBody;
    Emb   : IPCB_EmbeddedBoard;
Begin
    Result := 0;
    Found := False;
    Oid := Obj.ObjectId;
    Try
        If Oid = ePadObject Then
        Begin
            Pad := Obj;
            If WantY Then Result := Pad.y Else Result := Pad.x;
            Found := True;
        End
        Else If Oid = eViaObject Then
        Begin
            Via := Obj;
            If WantY Then Result := Via.y Else Result := Via.x;
            Found := True;
        End
        Else If Oid = eComponentObject Then
        Begin
            Comp := Obj;
            If WantY Then Result := Comp.y Else Result := Comp.x;
            Found := True;
        End
        Else If Oid = eComponentBodyObject Then
        Begin
            { IPCB_ComponentBody has no x/y on AD21: even a read inside Try
              halts the script. Read on 25 and later, where it was measured;
              elsewhere Bounds* give the extent. The version is asked in an
              If of its own, before the member is reached. }
            If AltiumVersionCode(0) >= 2500 Then
            Begin
                Body := Obj;
                If WantY Then Result := Body.y Else Result := Body.x;
                Found := True;
            End;
        End
        Else If Oid = eTextObject Then
        Begin
            Txt := Obj;
            If WantY Then Result := Txt.YLocation Else Result := Txt.XLocation;
            Found := True;
        End
        Else If Oid = eArcObject Then
        Begin
            Arc := Obj;
            If WantY Then Result := Arc.YCenter Else Result := Arc.XCenter;
            Found := True;
        End
        Else If Oid = eFillObject Then
        Begin
            Fill := Obj;
            If WantY Then Result := Fill.Y1Location Else Result := Fill.X1Location;
            Found := True;
        End
        { The members PCB_PlaceEmbeddedBoard writes the array place to. }
        Else If Oid = eEmbeddedBoardObject Then
        Begin
            Emb := Obj;
            If WantY Then Result := Emb.YLocation Else Result := Emb.XLocation;
            Found := True;
        End;
    Except
        Found := False;
    End;
End;

Function PCBConnRedundant(Conn : IPCB_Connection) : String;
Begin
    Result := BoolToJsonStr(Conn.IsRedundant);
End;

Function PCBConnMode(Conn : IPCB_Connection) : String;
Var
    M : Integer;
Begin
    M := Conn.Mode;
    Result := IntToStr(M);
End;

Function PCBGetMask(Obj : IPCB_Primitive; PropName : String) : String;
Var
    Via    : IPCB_Via;
    AsPad  : IPCB_Pad;
    AsPrim : IPCB_Primitive;
    Cache  : TPadCache;
Begin
    Result := '';
    If Obj.ObjectId = eViaObject Then
    Begin
        Via := Obj;
        AsPad := Via;
    End
    Else If Obj.ObjectId = ePadObject Then
        AsPad := Obj
    Else Exit;
    AsPrim := AsPad;
    If PropName = 'SolderMaskFromHoleEdge' Then
    Begin
        Result := BoolToJsonStr(AsPrim.SolderMaskExpansionFromHoleEdge);
        Exit;
    End;
    Cache := AsPrim.GetState_Cache;
    If PropName = 'SolderMaskExpansion' Then
        Result := FloatToJsonStr(CoordToMilsF(Cache.SolderMaskExpansion))
    Else If PropName = 'SolderMaskBottomExpansion' Then
        Result := FloatToJsonStr(CoordToMilsF(Cache.SolderMaskBottomExpansion))
    Else If PropName = 'SolderMaskSeparate' Then
        Result := BoolToJsonStr(Cache.UseSeparateExpansions)
    Else If PropName = 'SolderMaskManual' Then
        Result := BoolToJsonStr(Cache.SolderMaskExpansionValid = eCacheManual);
End;

Function PCBGetViaFlag(Obj : IPCB_Primitive; PropName : String) : String;
Var
    Via : IPCB_Via;
    Pad : IPCB_Pad;
Begin
    Result := '';
    If Obj.ObjectId = eViaObject Then
    Begin
        Via := Obj;
        If PropName = 'IsTenting_Top' Then Result := BoolToJsonStr(Via.IsTenting_Top)
        Else If PropName = 'IsTenting_Bottom' Then Result := BoolToJsonStr(Via.IsTenting_Bottom)
        Else If PropName = 'IsTestpoint_Top' Then Result := BoolToJsonStr(Via.IsTestpoint_Top)
        Else If PropName = 'IsTestpoint_Bottom' Then Result := BoolToJsonStr(Via.IsTestpoint_Bottom)
        Else If PropName = 'IsAssyTestpoint_Top' Then Result := BoolToJsonStr(Via.IsAssyTestpoint_Top)
        Else If PropName = 'IsAssyTestpoint_Bottom' Then Result := BoolToJsonStr(Via.IsAssyTestpoint_Bottom);
    End
    Else If Obj.ObjectId = ePadObject Then
    Begin
        Pad := Obj;
        If PropName = 'IsTestpoint_Top' Then Result := BoolToJsonStr(Pad.IsTestpoint_Top)
        Else If PropName = 'IsTestpoint_Bottom' Then Result := BoolToJsonStr(Pad.IsTestpoint_Bottom)
        Else If PropName = 'IsAssyTestpoint_Top' Then Result := BoolToJsonStr(Pad.IsAssyTestpoint_Top)
        Else If PropName = 'IsAssyTestpoint_Bottom' Then Result := BoolToJsonStr(Pad.IsAssyTestpoint_Bottom);
    End;
End;

Function PCBStackName(M : Integer) : String;
Begin
    If M = ePadMode_Simple Then Result := 'simple'
    Else If M = ePadMode_LocalStack Then Result := 'top-middle-bottom'
    Else If M = ePadMode_ExternalStack Then Result := 'full-stack'
    Else Result := 'unknown';
End;

Function PCBGetStack(Obj : IPCB_Primitive; PropName : String) : String;
Var
    Via : IPCB_Via;
    Pad : IPCB_Pad;
Begin
    Result := '';
    If Obj.ObjectId = eViaObject Then
    Begin
        Via := Obj;
        If PropName = 'Mode' Then Result := PCBStackName(Via.Mode)
        { A simple via stores no middle size: SizeMid reads 0 there, and   }
        { that is the right answer (the top size serves every layer).      }
        Else If PropName = 'SizeTop' Then Result := FloatToJsonStr(CoordToMilsF(Via.SizeOnLayer(eTopLayer)))
        Else If PropName = 'SizeMid' Then Result := FloatToJsonStr(CoordToMilsF(Via.SizeOnLayer(eMidLayers)))
        Else If PropName = 'SizeBottom' Then Result := FloatToJsonStr(CoordToMilsF(Via.SizeOnLayer(eBottomLayer)));
    End
    Else If Obj.ObjectId = ePadObject Then
    Begin
        Pad := Obj;
        If PropName = 'Mode' Then Result := PCBStackName(Pad.Mode);
    End;
End;

Function PCBGetPoly(Obj : IPCB_Primitive; PropName : String) : String;
Var
    Poly : IPCB_Polygon;
    Area : Double;
Begin
    Result := '';
    Poly := Obj;
    If PropName = 'Grid' Then Result := FloatToJsonStr(CoordToMilsF(Poly.Grid))
    Else If PropName = 'TrackSize' Then Result := FloatToJsonStr(CoordToMilsF(Poly.TrackSize))
    Else If PropName = 'MinTrack' Then Result := FloatToJsonStr(CoordToMilsF(Poly.MinTrack))
    Else If PropName = 'ArcApproximation' Then Result := FloatToJsonStr(CoordToMilsF(Poly.ArcApproximation))
    Else If PropName = 'NeckWidthThreshold' Then Result := FloatToJsonStr(CoordToMilsF(Poly.NeckWidthThreshold))
    Else If PropName = 'IslandAreaThreshold' Then
    Begin
        Area := Poly.IslandAreaThreshold;
        Result := FloatToJsonStr(Area / 100000000.0);
    End
    Else If PropName = 'PolyHatchStyle' Then Result := IntToStr(Poly.PolyHatchStyle)
    Else If PropName = 'PourOver' Then Result := IntToStr(Poly.PourOver)
    Else If PropName = 'UseOctagons' Then Result := BoolToJsonStr(Poly.UseOctagons)
    Else If PropName = 'PourIndex' Then Result := IntToStr(Poly.PourIndex)
    Else If PropName = 'Poured' Then Result := BoolToJsonStr(Poly.Poured);
End;

Function PCBGetBounds(Obj : IPCB_Primitive; PropName : String) : String;
Var
    Box : TCoordRect;
Begin
    Box := Obj.BoundingRectangle;
    If PropName = 'BoundsLeft' Then Result := FloatToJsonStr(CoordToMilsF(Box.Left))
    Else If PropName = 'BoundsBottom' Then Result := FloatToJsonStr(CoordToMilsF(Box.Bottom))
    Else If PropName = 'BoundsRight' Then Result := FloatToJsonStr(CoordToMilsF(Box.Right))
    Else If PropName = 'BoundsTop' Then Result := FloatToJsonStr(CoordToMilsF(Box.Top))
    Else Result := '';
End;

Procedure PCBSetComponentUnion(Comp : IPCB_Component; UIndex : Integer);
Var
    GIter : IPCB_GroupIterator;
    Prim  : IPCB_Primitive;
Begin
    Try Comp.SetState_UnionIndex := UIndex; Except NoteWriteFailed('component UnionIndex'); End;
    Try Comp.Name.SetState_UnionIndex := UIndex; Except NoteWriteFailed('designator UnionIndex'); End;
    Try Comp.Comment.SetState_UnionIndex := UIndex; Except NoteWriteFailed('comment UnionIndex'); End;
    GIter := Comp.GroupIterator_Create;
    Try
        { The kinds a component owns that carry a union index, never      }
        { AllObjects: an unfiltered walk can hand back an object the       }
        { scripting engine cannot cast, an access violation no Try        }
        { catches (#44).                                                   }
        GIter.AddFilter_ObjectSet(MkSet(eTrackObject, eArcObject,
            ePadObject, eViaObject, eFillObject, eRegionObject,
            eTextObject, eComponentBodyObject));
        GIter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Prim := GIter.FirstPCBObject;
        While Prim <> Nil Do
        Begin
            Prim.BeginModify;
            Try Prim.SetState_UnionIndex := UIndex; Except NoteWriteFailed('primitive UnionIndex'); End;
            Prim.EndModify;
            Prim := GIter.NextPCBObject;
        End;
    Finally
        Comp.GroupIterator_Destroy(GIter);
    End;
End;

Function ComponentBodyKind(Body : IPCB_ComponentBody) : String;
Var
    Model : IPCB_Model;
    Kind  : Integer;
Begin
    Result := 'unknown';
    Model := Nil;
    Try Model := Body.Model; Except Model := Nil; End;
    If Model = Nil Then Exit;
    Kind := -1;
    Try Kind := Model.ModelType; Except Kind := -1; End;
    If Kind = 0 Then Result := 'extruded'
    Else If Kind = 1 Then Result := 'step'
    Else If Kind = 2 Then Result := 'cylinder'
    Else If Kind = 3 Then Result := 'sphere'
    Else If Kind >= 0 Then Result := 'type_' + IntToStr(Kind);
End;

Function ComponentBodyScan(Comp : IPCB_Component; WantList : Boolean; Var MaxOverall : Integer; Var Count : Integer; Var StepCount : Integer) : String;
Var
    GIter : IPCB_GroupIterator;
    Body  : IPCB_ComponentBody;
    Overall, Standoff : Integer;
    Ident, LayerName, Kind : String;
Begin
    Result := '';
    MaxOverall := 0;
    Count := 0;
    StepCount := 0;
    GIter := Comp.GroupIterator_Create;
    Try
        GIter.AddFilter_ObjectSet(MkSet(eComponentBodyObject));
        GIter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
        Body := GIter.FirstPCBObject;
        While Body <> Nil Do
        Begin
            Overall := 0;
            Try Overall := Body.OverallHeight; Except Overall := 0; End;
            If (Count = 0) Or (Overall > MaxOverall) Then MaxOverall := Overall;
            Inc(Count);
            Kind := ComponentBodyKind(Body);
            If Kind = 'step' Then Inc(StepCount);
            If WantList Then
            Begin
                Standoff := 0;
                Try Standoff := Body.StandoffHeight; Except Standoff := 0; End;
                Ident := '';
                Try Ident := Body.Identifier; Except Ident := ''; End;
                LayerName := '';
                Try LayerName := LayerDisplayName(Body.Layer); Except LayerName := ''; End;
                If Result <> '' Then Result := Result + ',';
                Result := Result + '{"identifier":"' + EscapeJsonString(Ident)
                    + '","kind":"' + Kind
                    + '","layer":"' + EscapeJsonString(LayerName)
                    + '","standoff_mils":' + FloatToJsonStr(CoordToMilsF(Standoff))
                    + ',"overall_mils":' + FloatToJsonStr(CoordToMilsF(Overall)) + '}';
            End;
            Body := GIter.NextPCBObject;
        End;
    Finally
        Comp.GroupIterator_Destroy(GIter);
    End;
End;

Function ComponentModelHeightJson(Comp : IPCB_Component) : String;
Var
    MaxOverall, Count, StepCount : Integer;
Begin
    ComponentBodyScan(Comp, False, MaxOverall, Count, StepCount);
    If Count > 0 Then Result := FloatToJsonStr(CoordToMilsF(MaxOverall))
    Else Result := '';
End;

Function EmbeddedBoardRotation(Obj : IPCB_Primitive) : String;
Var
    Emb : IPCB_EmbeddedBoard;
Begin
    Emb := Obj;
    Result := FloatToJsonStr(Emb.Rotation);
End;

Function EmbeddedBoardMirror(Obj : IPCB_Primitive) : String;
Var
    Emb : IPCB_EmbeddedBoard;
Begin
    Emb := Obj;
    Result := BoolToJsonStr(Emb.MirrorFlag);
End;

Function GetPCBProperty(Obj : IPCB_Primitive; PropName : String) : String;
Var
    Track : IPCB_Track;
    Arc   : IPCB_Arc;
    Pad   : IPCB_Pad;
    Via   : IPCB_Via;
    Comp  : IPCB_Component;
    Txt   : IPCB_Text;
    Rgn   : IPCB_Region;
    Poly  : IPCB_Polygon;
    Body  : IPCB_ComponentBody;
    Conn  : IPCB_Connection;
    Oid   : Integer;
    PosVal : Integer;
    PosFound, FreeFlag : Boolean;
Begin
    Result := '';
    Try
        Oid := Obj.ObjectId;
        { Base IPCB_Primitive members, valid to read on ANY primitive. }
        If PropName = 'ObjectId'        Then Result := IntToStr(Oid)
        Else If (PropName = 'X') Or (PropName = 'Y') Then
        Begin
            PosVal := PCBPrimitivePos(Obj, PropName = 'Y', PosFound);
            If PosFound Then
                Result := FloatToJsonStr(CoordToMilsF(PosVal))   { sub-mil coordinates: local patch 2026-09-18 }
            Else
            Begin
                { A track has two ends and a region has an outline, so       }
                { answering with either would be a coordinate the caller     }
                { would then act on. Say it is not on this type instead.     }
                NotePropertyDiag('unreadable', PropName);
                Result := '';
            End;
        End
        Else If PropName = 'Layer'      Then Result := LayerDisplayName(Obj.Layer)
        Else If PropName = 'Descriptor' Then Result := Obj.Descriptor
        { Read only, on any board object: Altium's longer description,  }
        { whether DRC flagged it, its unique id (empty on tracks and     }
        { vias) and whether it is copper that carries a net.             }
        Else If PropName = 'DetailString' Then Result := Obj.GetState_DetailString
        Else If PropName = 'DRCError' Then Result := BoolToJsonStr(Obj.DRCError)
        Else If PropName = 'UniqueID' Then Result := Obj.UniqueID
        Else If PropName = 'UniqueId' Then Result := Obj.UniqueID
        Else If PropName = 'IsElectricalPrim' Then Result := BoolToJsonStr(Obj.IsElectricalPrim)
        Else If PropName = 'Selected'   Then Result := BoolToJsonStr(Obj.Selected)
        { Hidden from view (a component's designator or comment switched  }
        { off, say); read only.                                           }
        Else If PropName = 'IsHidden'   Then Result := BoolToJsonStr(Obj.IsHidden)
        { Owned by no placed part or other group object, by Altium's own     }
        { test (an IPCB_Primitive member, so any board object answers it);  }
        { read only.                                                         }
        Else If PropName = 'IsFreePrimitive' Then
        Begin
            FreeFlag := Obj.IsFreePrimitive;
            Result := BoolToJsonStr(FreeFlag);
        End
        { 'Net.Name' is accepted as well as 'Net'. Designator.Text and
          Comment.Text are already accepted alongside their bare forms,
          so a caller who used one of those infers a dotted rule that
          held twice and failed here, silently, returning empty as
          though the copper had no net. Measured: a session concluded
          the bridge could not attribute copper to a net at all and
          stopped, when the property was simply spelled differently. }
        Else If (PropName = 'Net') Or (PropName = 'Net.Name') Then
        Begin
            { Poured copper carries no net of its own: the pour that made it }
            { does, the same owner PCB_LayoutModel reads. A poured region    }
            { read as netless, and a Net filter could not find it.           }
            If Obj.Net <> Nil Then
            Begin
                Result := Obj.Net.Name;
            End
            Else
            Begin
                If Obj.InPolygon Then
                Begin
                    If Obj.Polygon <> Nil Then
                    Begin
                        If Obj.Polygon.Net <> Nil Then Result := Obj.Polygon.Net.Name;
                    End;
                End;
            End;
        End
        { WHAT A PRIMITIVE BELONGS TO. The walk below takes every primitive  }
        { on the board, so a footprint's own tracks and a hatched pour's     }
        { tracks come through with the routing, on the same copper layers,   }
        { and a filter on Layer alone cannot keep to routing. These let it:  }
        { InComponent=false|InPolygon=false is free copper.                  }
        Else If PropName = 'InComponent' Then
        Begin
            Result := BoolToJsonStr(Obj.InComponent);
        End
        Else If PropName = 'InPolygon' Then
        Begin
            Result := BoolToJsonStr(Obj.InPolygon);
        End
        Else If PropName = 'IsKeepout' Then
        Begin
            Result := BoolToJsonStr(Obj.IsKeepout);
        End
        { What a keepout keeps out: the Keepout Restrictions in the       }
        { Properties panel. Copper alone is a wall polygons stop at while }
        { tracks, vias and pads may still cross it.                       }
        { Only asked of the four objects that have them: asked of a via,  }
        { the property raised 'Undeclared identifier' as a modal.          }
        Else If (PropName = 'IsKeepoutForCopper') Or (PropName = 'IsKeepoutForTrack') Or
                (PropName = 'IsKeepoutForVia') Or (PropName = 'IsKeepoutForSMDPad') Or
                (PropName = 'IsKeepoutForTHPad') Then
        Begin
            If (Oid = eTrackObject) Or (Oid = eArcObject) Or (Oid = eFillObject) Or
               (Oid = eRegionObject) Then
            Begin
                If PropName = 'IsKeepoutForCopper' Then Result := BoolToJsonStr(Obj.IsKeepoutForCopper);
                If PropName = 'IsKeepoutForTrack' Then Result := BoolToJsonStr(Obj.IsKeepoutForTrack);
                If PropName = 'IsKeepoutForVia' Then Result := BoolToJsonStr(Obj.IsKeepoutForVia);
                If PropName = 'IsKeepoutForSMDPad' Then Result := BoolToJsonStr(Obj.IsKeepoutForSMDPad);
                If PropName = 'IsKeepoutForTHPad' Then Result := BoolToJsonStr(Obj.IsKeepoutForTHPad);
            End;
        End
        Else If PropName = 'TearDrop' Then
        Begin
            Result := BoolToJsonStr(Obj.TearDrop);
        End
        Else If PropName = 'Locked' Then
        Begin
            Result := BoolToJsonStr(Not Obj.Moveable);
        End
        Else If PropName = 'Component' Then
        Begin
            { The owning footprint's designator; empty for a free primitive. }
            If Obj.InComponent Then
            Begin
                If Obj.Component <> Nil Then Result := Obj.Component.Name.Text;
            End;
        End
        { Subtype members. DelphiScript resolves members against the DECLARED }
        { type, so Obj.X1 on an IPCB_Primitive is "Undeclared identifier".    }
        { Narrow to a typed local via ObjectId (no Forward casts in script).  }
        { A ratsnest line has two ends the same way a track does. }
        Else If PropName = 'X1' Then
        Begin
            If Oid = eTrackObject Then Begin Track := Obj; Result := FloatToJsonStr(CoordToMilsF(Track.X1)); End
            Else If Oid = eConnectionObject Then Begin Conn := Obj; Result := FloatToJsonStr(CoordToMilsF(Conn.X1)); End;
        End
        Else If PropName = 'Y1' Then
        Begin
            If Oid = eTrackObject Then Begin Track := Obj; Result := FloatToJsonStr(CoordToMilsF(Track.Y1)); End
            Else If Oid = eConnectionObject Then Begin Conn := Obj; Result := FloatToJsonStr(CoordToMilsF(Conn.Y1)); End;
        End
        Else If PropName = 'X2' Then
        Begin
            If Oid = eTrackObject Then Begin Track := Obj; Result := FloatToJsonStr(CoordToMilsF(Track.X2)); End
            Else If Oid = eConnectionObject Then Begin Conn := Obj; Result := FloatToJsonStr(CoordToMilsF(Conn.X2)); End;
        End
        Else If PropName = 'Y2' Then
        Begin
            If Oid = eTrackObject Then Begin Track := Obj; Result := FloatToJsonStr(CoordToMilsF(Track.Y2)); End
            Else If Oid = eConnectionObject Then Begin Conn := Obj; Result := FloatToJsonStr(CoordToMilsF(Conn.Y2)); End;
        End
        Else If PropName = 'Layer1' Then
        Begin
            If Oid = eConnectionObject Then Begin Conn := Obj; Result := LayerDisplayName(Conn.Layer1); End;
        End
        Else If PropName = 'Layer2' Then
        Begin
            If Oid = eConnectionObject Then Begin Conn := Obj; Result := LayerDisplayName(Conn.Layer2); End;
        End
        Else If PropName = 'IsRedundant' Then
        Begin
            If Oid = eConnectionObject Then Begin Conn := Obj; Result := PCBConnRedundant(Conn); End;
        End
        Else If PropName = 'Mode' Then
        Begin
            If Oid = eConnectionObject Then Begin Conn := Obj; Result := PCBConnMode(Conn); End
            Else If (Oid = eViaObject) Or (Oid = ePadObject) Then Result := PCBGetStack(Obj, PropName);
        End
        Else If (PropName = 'SizeTop') Or (PropName = 'SizeMid') Or
                (PropName = 'SizeBottom') Then
            Result := PCBGetStack(Obj, PropName)
        { A fill's or a region's solder and paste mask, by ObjectId first: }
        { the same names on a pad or a via take the routes below.          }
        Else If FillMaskOwner(Oid) And FillMaskProperty(PropName) Then
            Result := FillMaskRead(Obj, PropName)
        Else If (PropName = 'SolderMaskExpansion') Or
                (PropName = 'SolderMaskBottomExpansion') Or
                (PropName = 'SolderMaskSeparate') Or
                (PropName = 'SolderMaskManual') Or
                (PropName = 'SolderMaskFromHoleEdge') Then
            Result := PCBGetMask(Obj, PropName)
        Else If (PropName = 'IsTenting_Top') Or (PropName = 'IsTenting_Bottom') Or
                (PropName = 'IsTestpoint_Top') Or (PropName = 'IsTestpoint_Bottom') Or
                (PropName = 'IsAssyTestpoint_Top') Or
                (PropName = 'IsAssyTestpoint_Bottom') Then
            Result := PCBGetViaFlag(Obj, PropName)
        Else If (PropName = 'BoundsLeft') Or (PropName = 'BoundsBottom') Or
                (PropName = 'BoundsRight') Or (PropName = 'BoundsTop') Then
            Result := PCBGetBounds(Obj, PropName)
        Else If PropName = 'UnionIndex' Then
            Result := IntToStr(Obj.UnionIndex)
        Else If PropName = 'Identifier' Then
        Begin
            If Oid = eComponentBodyObject Then Begin Body := Obj; Result := Body.Identifier; End;
        End
        Else If PropName = 'Width' Then
        Begin
            If Oid = eTrackObject Then Begin Track := Obj; Result := FloatToJsonStr(CoordToMilsF(Track.Width)); End
            Else If Oid = eArcObject Then Begin Arc := Obj; Result := FloatToJsonStr(CoordToMilsF(Arc.LineWidth)); End
            Else If Oid = eTextObject Then Begin Txt := Obj; Result := FloatToJsonStr(CoordToMilsF(Txt.Width)); End;
        End
        Else If PropName = 'XCenter' Then
        Begin
            If Oid = eArcObject Then Begin Arc := Obj; Result := FloatToJsonStr(CoordToMilsF(Arc.XCenter)); End;
        End
        Else If PropName = 'YCenter' Then
        Begin
            If Oid = eArcObject Then Begin Arc := Obj; Result := FloatToJsonStr(CoordToMilsF(Arc.YCenter)); End;
        End
        Else If PropName = 'Radius' Then
        Begin
            If Oid = eArcObject Then Begin Arc := Obj; Result := FloatToJsonStr(CoordToMilsF(Arc.Radius)); End;
        End
        Else If PropName = 'StartAngle' Then
        Begin
            If Oid = eArcObject Then Begin Arc := Obj; Result := FloatToJsonStr(Arc.StartAngle); End;
        End
        Else If PropName = 'EndAngle' Then
        Begin
            If Oid = eArcObject Then Begin Arc := Obj; Result := FloatToJsonStr(Arc.EndAngle); End;
        End
        Else If PropName = 'HoleSize' Then
        Begin
            If Oid = ePadObject Then Begin Pad := Obj; Result := FloatToJsonStr(CoordToMilsF(Pad.HoleSize)); End
            Else If Oid = eViaObject Then Begin Via := Obj; Result := FloatToJsonStr(CoordToMilsF(Via.HoleSize)); End;
        End
        Else If PropName = 'TopXSize' Then
        Begin
            If Oid = ePadObject Then Begin Pad := Obj; Result := FloatToJsonStr(CoordToMilsF(Pad.TopXSize)); End;
        End
        Else If PropName = 'TopYSize' Then
        Begin
            If Oid = ePadObject Then Begin Pad := Obj; Result := FloatToJsonStr(CoordToMilsF(Pad.TopYSize)); End;
        End
        Else If PropName = 'TopShape' Then
        Begin
            If Oid = ePadObject Then Begin Pad := Obj; Result := IntToStr(Pad.TopShape); End;
        End
        { The bottom copper: a simple pad's top size serves every layer, a  }
        { stacked one keeps its own.                                       }
        { The same shape as a word, with the comparisons the library pad   }
        { reader makes (get_pad_geometry): the ordinal is not documented.  }
        Else If PropName = 'TopShapeName' Then
        Begin
            If Oid = ePadObject Then
            Begin
                Pad := Obj;
                If Pad.TopShape = eRectangular Then Result := 'rectangular'
                Else If Pad.TopShape = eOctagonal Then Result := 'octagonal'
                Else If Pad.TopShape = eRoundedRectangular Then Result := 'roundrectangle'
                Else If ShapeIsCustom(Pad.TopShape) Then Result := 'custom'
                Else Result := 'round';
            End;
        End
        Else If PropName = 'BotXSize' Then
        Begin
            If Oid = ePadObject Then Begin Pad := Obj; Result := FloatToJsonStr(CoordToMilsF(Pad.BotXSize)); End;
        End
        Else If PropName = 'BotYSize' Then
        Begin
            If Oid = ePadObject Then Begin Pad := Obj; Result := FloatToJsonStr(CoordToMilsF(Pad.BotYSize)); End;
        End
        Else If PropName = 'Plated' Then
        Begin
            If Oid = ePadObject Then Begin Pad := Obj; Result := BoolToJsonStr(Pad.Plated); End;
        End
        { A pad's drill: round, square or slot. For a slot HoleSize is its }
        { width and HoleWidth its overall length; HoleRotation turns the   }
        { drill within the pad, on top of the pad's own Rotation.          }
        Else If PropName = 'HoleType' Then
        Begin
            If Oid = ePadObject Then
            Begin
                Pad := Obj;
                If Pad.HoleType = eSlotHole Then Result := 'slot'
                Else If Pad.HoleType = eSquareHole Then Result := 'square'
                Else Result := 'round';
            End;
        End
        Else If PropName = 'HoleWidth' Then
        Begin
            If Oid = ePadObject Then Begin Pad := Obj; Result := FloatToJsonStr(CoordToMilsF(Pad.HoleWidth)); End;
        End
        Else If PropName = 'HoleRotation' Then
        Begin
            If Oid = ePadObject Then Begin Pad := Obj; Result := FloatToJsonStr(Pad.HoleRotation); End;
        End
        Else If PropName = 'Size' Then
        Begin
            If Oid = eViaObject Then Begin Via := Obj; Result := FloatToJsonStr(CoordToMilsF(Via.Size)); End
            Else If Oid = eTextObject Then Begin Txt := Obj; Result := FloatToJsonStr(CoordToMilsF(Txt.Size)); End;
        End
        Else If PropName = 'Rotation' Then
        Begin
            If Oid = eComponentObject Then Begin Comp := Obj; Result := FloatToJsonStr(Comp.Rotation); End
            Else If Oid = ePadObject Then Begin Pad := Obj; Result := FloatToJsonStr(Pad.Rotation); End
            Else If Oid = eTextObject Then Begin Txt := Obj; Result := FloatToJsonStr(Txt.Rotation); End
            Else If Oid = eEmbeddedBoardObject Then Result := EmbeddedBoardRotation(Obj);
        End
        Else If PropName = 'Pattern' Then
        Begin
            If Oid = eComponentObject Then Begin Comp := Obj; Result := Comp.Pattern; End;
        End
        { A placed component's Component Type (Standard, Graphical ...) by }
        { the name obj_modify takes (ComponentKindName).                   }
        Else If PropName = 'ComponentKind' Then
        Begin
            If Oid = eComponentObject Then Begin Comp := Obj; Result := ComponentKindName(Comp.ComponentKind); End;
        End
        Else If PropName = 'SourceDesignator' Then
        Begin
            If Oid = eComponentObject Then Begin Comp := Obj; Result := Comp.SourceDesignator; End;
        End
        { The schematic link of a placed part: the UniqueId of the symbol it }
        { came from and the sheet-symbol path above it, the pair a multi-   }
        { channel design needs to tell its copies apart. A board part has   }
        { no UniqueId of its own that the schematic matches on.             }
        Else If PropName = 'SourceUniqueId' Then
        Begin
            If Oid = eComponentObject Then Begin Comp := Obj; Result := Comp.SourceUniqueId; End;
        End
        Else If PropName = 'SourceHierarchicalPath' Then
        Begin
            If Oid = eComponentObject Then Begin Comp := Obj; Result := Comp.SourceHierarchicalPath; End;
        End
        Else If PropName = 'SourceLibReference' Then
        Begin
            If Oid = eComponentObject Then Begin Comp := Obj; Result := Comp.SourceLibReference; End;
        End
        Else If PropName = 'SourceFootprintLibrary' Then
        Begin
            If Oid = eComponentObject Then Begin Comp := Obj; Result := Comp.SourceFootprintLibrary; End;
        End
        Else If PropName = 'SourceComponentLibrary' Then
        Begin
            If Oid = eComponentObject Then Begin Comp := Obj; Result := Comp.SourceComponentLibrary; End;
        End
        Else If PropName = 'Name' Then
        Begin
            { Component Name is an IPCB_Text; return its .Text, not the object }
            { (Dispatch->OleStr otherwise crashed EscapeJsonString via modal). }
            { A pad's Name is its designator, a plain string. It read as empty, }
            { so a Name=1 filter matched no pad at all.                        }
            If Oid = eComponentObject Then Begin Comp := Obj; Result := Comp.Name.Text; End;
            If Oid = ePadObject Then Begin Pad := Obj; Result := Pad.Name; End;
            { A region's Name: a plain string (IterateRegions.pas reads it). }
            If Oid = eRegionObject Then Begin Rgn := Obj; Result := Rgn.Name; End;
            { A polygon's Name, as the Polygon Pour dialog shows it (#125). }
            If Oid = ePolyObject Then Begin Poly := Obj; Result := Poly.Name; End;
        End
        Else If (PropName = 'Designator') Or (PropName = 'Designator.Text') Then
        Begin
            { A pad's designator is its Name, so Designator reads it too. }
            If Oid = eComponentObject Then Begin Comp := Obj; Result := Comp.Name.Text; End;
            If Oid = ePadObject Then Begin Pad := Obj; Result := Pad.Name; End;
        End
        Else If (PropName = 'Comment') Or (PropName = 'Comment.Text') Then
        Begin
            If Oid = eComponentObject Then Begin Comp := Obj; Result := Comp.Comment.Text; End;
        End
        Else If PropName = 'Text' Then
        Begin
            If Oid = eTextObject Then Begin Txt := Obj; Result := Txt.Text; End;
        End
        { A text's height and stroke width under the names a caller reaches  }
        { for (Altium's own are Size and Width), and whether it is a        }
        { component's designator or comment, so a filter can pick those out. }
        { On a component Height is the footprint's Height field and        }
        { ModelHeight its tallest 3D body ('' with none): both, unchosen.  }
        Else If PropName = 'Height' Then
        Begin
            If Oid = eTextObject Then Begin Txt := Obj; Result := FloatToJsonStr(CoordToMilsF(Txt.Size)); End
            Else If Oid = eComponentObject Then
            Begin
                Comp := Obj;
                Result := FloatToJsonStr(CoordToMilsF(Comp.Height));
            End;
        End
        Else If PropName = 'ModelHeight' Then
        Begin
            If Oid = eComponentObject Then Begin Comp := Obj; Result := ComponentModelHeightJson(Comp); End;
        End
        Else If PropName = 'StrokeWidth' Then
        Begin
            If Oid = eTextObject Then Begin Txt := Obj; Result := FloatToJsonStr(CoordToMilsF(Txt.Width)); End;
        End
        Else If PropName = 'IsDesignator' Then
        Begin
            If Oid = eTextObject Then Begin Txt := Obj; Result := BoolToJsonStr(Txt.IsDesignator); End;
        End
        Else If PropName = 'IsComment' Then
        Begin
            If Oid = eTextObject Then Begin Txt := Obj; Result := BoolToJsonStr(Txt.IsComment); End;
        End
        Else If PropName = 'UseTTFonts' Then
        Begin
            If Oid = eTextObject Then Begin Txt := Obj; Result := BoolToJsonStr(Txt.UseTTFonts); End;
        End
        Else If PropName = 'MirrorFlag' Then
        Begin
            If Oid = eTextObject Then Begin Txt := Obj; Result := BoolToJsonStr(Txt.MirrorFlag); End
            Else If Oid = eEmbeddedBoardObject Then Result := EmbeddedBoardMirror(Obj);
        End
        { WRITABLE AND UNREADABLE IS THE SAME BUG IN THE OTHER DIRECTION.
          These three were added to the writer and not to this reader, so
          a caller could set a pour option and had no way to confirm it,
          which is the exact failure the writer was fixed for. Found by
          asking for them on a live board and being told they are not PCB
          properties. }
        Else If PropName = 'RemoveDead' Then
        Begin
            If Oid = ePolyObject Then
            Begin Poly := Obj; Result := BoolToJsonStr(Poly.RemoveDead); End;
        End
        Else If PropName = 'RemoveNarrowNecks' Then
        Begin
            If Oid = ePolyObject Then
            Begin Poly := Obj; Result := BoolToJsonStr(Poly.RemoveNarrowNecks); End;
        End
        Else If PropName = 'RemoveIslandsByArea' Then
        Begin
            If Oid = ePolyObject Then
            Begin Poly := Obj; Result := BoolToJsonStr(Poly.RemoveIslandsByArea); End;
        End
        { The rest of the Polygon Pour dialog (issue #125), see PCBGetPoly. }
        Else If (PropName = 'Grid') Or (PropName = 'TrackSize') Or
                (PropName = 'MinTrack') Or (PropName = 'ArcApproximation') Or
                (PropName = 'NeckWidthThreshold') Or
                (PropName = 'IslandAreaThreshold') Or
                (PropName = 'PolyHatchStyle') Or (PropName = 'PourOver') Or
                (PropName = 'UseOctagons') Or (PropName = 'PourIndex') Or
                (PropName = 'Poured') Then
        Begin
            If Oid = ePolyObject Then Result := PCBGetPoly(Obj, PropName);
        End
        Else If PropName = 'StandoffHeight' Then
        Begin
            If Oid = eComponentBodyObject Then
            Begin Body := Obj; Result := FloatToJsonStr(CoordToMilsF(Body.StandoffHeight)); End;
        End
        Else If PropName = 'OverallHeight' Then
        Begin
            If Oid = eComponentBodyObject Then
            Begin Body := Obj; Result := FloatToJsonStr(CoordToMilsF(Body.OverallHeight)); End;
        End
        { A body's opacity, 0 (clear) to 1 (solid), as the Properties panel  }
        { shows it divided by 100. BodyOpacity3D is the member several      }
        { scripts in reference/ use; a bare Opacity is not one.             }
        Else If PropName = 'BodyOpacity3D' Then
        Begin
            If Oid = eComponentBodyObject Then
            Begin Body := Obj; Result := FloatToJsonStr(Body.BodyOpacity3D); End;
        End
        { A REGION'S KIND IS WHAT MAKES IT A BOARD CUTOUT, and nothing
          here could see it. Reported from a live board as the flag not
          being reachable through this API; it is
            Property Kind : TRegionKind Read GetState_Kind
                                        Write SetState_Kind;
          and we had simply never exposed it.

          Returned as a word rather than an ordinal. The numbers are not
          documented anywhere this project can verify, and publishing an
          unverified number invites a caller to write it back. }
        Else If ExtraPCBPropertyOwner(PropName) > 0 Then
            Result := PCBGetExtra(Obj, PropName)
        Else If (PropName = 'Kind') Or (PropName = 'RegionKind') Then
        Begin
            If Oid = eRegionObject Then
            Begin
                Rgn := Obj;
                If Rgn.Kind = eRegionKind_BoardCutout Then Result := 'board_cutout'
                Else If Rgn.Kind = eRegionKind_Cutout Then Result := 'cutout'
                Else If Rgn.Kind = eRegionKind_Copper Then Result := 'copper'
                Else If Rgn.Kind = eRegionKind_NamedRegion Then Result := 'named_region'
                Else If Rgn.Kind = eRegionKind_Cavity Then Result := 'cavity'
                Else Result := 'unknown';
            End;
        End;
    Except
        Result := '';
    End;
End;

Function IsLengthProperty(PropName : String) : Boolean;
Begin
    Result := (PropName = 'X') Or (PropName = 'Y') Or (PropName = 'X1') Or
        (PropName = 'Y1') Or (PropName = 'X2') Or (PropName = 'Y2') Or
        (PropName = 'Width') Or (PropName = 'HoleSize') Or
        (PropName = 'XCenter') Or (PropName = 'YCenter') Or (PropName = 'Radius') Or
        (PropName = 'TopXSize') Or (PropName = 'TopYSize') Or
        (PropName = 'StandoffHeight') Or (PropName = 'OverallHeight') Or
        (PropName = 'Height') Or (PropName = 'StrokeWidth') Or
        (PropName = 'ModelHeight') Or
        (PropName = 'Size') Or (PropName = 'BotXSize') Or
        (PropName = 'BotYSize') Or (PropName = 'HoleWidth') Or
        (PropName = 'SizeTop') Or (PropName = 'SizeMid') Or
        (PropName = 'SizeBottom') Or (PropName = 'SolderMaskExpansion') Or
        (PropName = 'SolderMaskBottomExpansion') Or
        (PropName = 'PasteMaskExpansion') Or
        (PropName = 'BoundsLeft') Or (PropName = 'BoundsBottom') Or
        (PropName = 'BoundsRight') Or (PropName = 'BoundsTop') Or
        (PropName = 'Grid') Or (PropName = 'TrackSize') Or
        (PropName = 'MinTrack') Or (PropName = 'ArcApproximation') Or
        (PropName = 'NeckWidthThreshold') Or
        (PropName = 'RowSpacing') Or (PropName = 'ColSpacing');
End;

Function FilterValueMatchesPCB(PropName, Actual, Expected : String) : Boolean;
Begin
    Result := (Actual = Expected);
    If Result Then Exit;
    If Not (IsLengthProperty(PropName) Or (PropName = 'Rotation')
        Or (PropName = 'HoleRotation') Or (PropName = 'StartAngle')
        Or (PropName = 'EndAngle') Or (PropName = 'UnionIndex')) Then Exit;
    Result := FilterNumbersEqual(Actual, Expected);
End;

Function MatchesFilterPCB(Obj : IPCB_Primitive; FilterStr : String) : Boolean;
Var
    Remaining, Condition, PropName, Expected, Actual, Op : String;
    PipePos, EqPos : Integer;
Begin
    Result := True;
    If FilterStr = '' Then Exit;
    Remaining := FilterStr;
    While Remaining <> '' Do
    Begin
        PipePos := Pos('|', Remaining);
        If PipePos > 0 Then
        Begin
            Condition := Copy(Remaining, 1, PipePos - 1);
            Remaining := Copy(Remaining, PipePos + 1, Length(Remaining));
        End
        Else Begin Condition := Remaining; Remaining := ''; End;
        { A condition that is not Name=Value matches nothing (see
          FilterProblem): skipped, it matched every object. }
        If Trim(Condition) = '' Then Continue;
        EqPos := FilterOpPos(Condition);
        Op := FilterOpText(Condition);
        If (EqPos < 2) Or (Op = '') Then Begin Result := False; Exit; End;
        PropName := Copy(Condition, 1, EqPos - 1);
        Expected := Copy(Condition, EqPos + Length(Op), Length(Condition));
        { Layer.In=A;B (Layer1.In, Layer2.In): the set of layers a       }
        { Layer~pattern stood for, put there by CanonicalLayerFilter.    }
        If (PropName = 'Layer.In') Or (PropName = 'Layer1.In')
            Or (PropName = 'Layer2.In') Then
        Begin
            Actual := GetPCBProperty(Obj, Copy(PropName, 1, Length(PropName) - 3));
            If FilterOpHolds(Op, Actual, Expected,
                    Pos(';' + Actual + ';', ';' + Expected + ';') > 0) Then Continue;
            Result := False;
            Exit;
        End;
        Actual := GetPCBProperty(Obj, PropName);
        If Not FilterOpHolds(Op, Actual, Expected,
                FilterValueMatchesPCB(PropName, Actual, Expected)) Then
        Begin
            Result := False;
            Exit;
        End;
    End;
End;

Function LayersMatchingPattern(Board : IPCB_Board; Pattern : String) : String;
Var
    Stack : IPCB_LayerStack_V7;
    Obj : IPCB_LayerObject_V7;
    I : Integer;
    L : TLayer;
    Internal, User : String;
Begin
    Result := '';
    Stack := Nil;
    Try Stack := Board.LayerStack_V7; Except Stack := Nil; End;
    For I := 1 To 1104 Do
    Begin
        If I <= 80 Then
        Begin
            L := I;
            Internal := LayerDisplayName(L);
            If Internal = 'Unknown' Then Continue;
        End
        Else
        Begin
            If I - 80 <= 16 Then Continue;
            L := MechLayerFromNumber(I - 80);
            If L = eNoLayer Then Break;
            Internal := 'Mechanical' + IntToStr(I - 80);
        End;
        User := '';
        If Stack <> Nil Then
        Begin
            Obj := Nil;
            Try Obj := Stack.LayerObject_V7[L]; Except Obj := Nil; End;
            If Obj <> Nil Then
                Try User := Obj.Name; Except User := ''; End;
        End;
        If FilterWildMatch(Internal, Pattern)
            Or ((User <> '') And FilterWildMatch(User, Pattern)) Then
            Result := Result + Internal + ';';
    End;
End;

Function CanonicalLayerFilter(Board : IPCB_Board; FilterStr : String;
    Var Bad : String) : String;
Var
    Remaining, Condition, PropName, Value, Op : String;
    PipePos, EqPos : Integer;
    L : TLayer;
Begin
    Result := '';
    Bad := '';
    Remaining := FilterStr;
    While Remaining <> '' Do
    Begin
        PipePos := Pos('|', Remaining);
        If PipePos > 0 Then
        Begin
            Condition := Copy(Remaining, 1, PipePos - 1);
            Remaining := Copy(Remaining, PipePos + 1, Length(Remaining));
        End
        Else Begin Condition := Remaining; Remaining := ''; End;
        EqPos := FilterOpPos(Condition);
        Op := FilterOpText(Condition);
        If (EqPos > 1) And (Op <> '') Then
        Begin
            PropName := Copy(Condition, 1, EqPos - 1);
            Value := Copy(Condition, EqPos + Length(Op), Length(Condition));
            If ((PropName = 'Layer') Or (PropName = 'Layer1') Or (PropName = 'Layer2'))
                And (Trim(Value) <> '') Then
            Begin
                If (Op = '=') Or (Op = '!=') Then
                Begin
                    L := eNoLayer;
                    Try L := ResolveLayerId(Board, Value); Except L := eNoLayer; End;
                    If L = eNoLayer Then
                    Begin
                        If Bad = '' Then Bad := Value;
                    End
                    Else
                        Condition := PropName + Op + LayerDisplayName(L);
                End
                Else If (Op = '~') Or (Op = '!~') Then
                Begin
                    { A pattern that names one layer becomes that layer, so }
                    { the walk is narrowed to it as an exact name is.       }
                    Value := LayersMatchingPattern(Board, Value);
                    If Op = '~' Then Op := '=' Else Op := '!=';
                    If (Value <> '') And (Pos(';', Value) = Length(Value)) Then
                        Condition := PropName + Op + Copy(Value, 1, Length(Value) - 1)
                    Else
                        Condition := PropName + '.In' + Op + Value;
                End;
            End;
        End;
        If Result <> '' Then Result := Result + '|';
        Result := Result + Condition;
    End;
End;

Procedure NarrowPCBWalk(Board : IPCB_Board; Iter : IPCB_BoardIterator;
    FilterStr : String);
Var
    Remaining, Condition, PropName, Expected, Name : String;
    PipePos, EqPos, SemiPos, InSet : Integer;
    OnLayer, Got : TLayer;
    OneLayer, Several : IPCB_LayerSet;
    HaveSet : Boolean;
Begin
    OnLayer := eNoLayer;
    HaveSet := False;
    InSet := 0;
    Remaining := FilterStr;
    While Remaining <> '' Do
    Begin
        PipePos := Pos('|', Remaining);
        If PipePos > 0 Then
        Begin
            Condition := Copy(Remaining, 1, PipePos - 1);
            Remaining := Copy(Remaining, PipePos + 1, Length(Remaining));
        End
        Else Begin Condition := Remaining; Remaining := ''; End;
        EqPos := FilterOpPos(Condition);
        If (EqPos > 1) And (FilterOpText(Condition) = '=') Then
        Begin
            PropName := Copy(Condition, 1, EqPos - 1);
            Expected := Copy(Condition, EqPos + 1, Length(Condition));
            If (PropName = 'Layer') And (OnLayer = eNoLayer) Then
            Begin
                Got := eNoLayer;
                Try Got := ResolveLayerId(Board, Expected); Except Got := eNoLayer; End;
                If (Got <> eNoLayer) And (LayerDisplayName(Got) = Expected) Then
                    OnLayer := Got;
            End
            Else If (PropName = 'Layer.In') And (Not HaveSet) And (Expected <> '') Then
            Begin
                HaveSet := True;
                Several := LayerSet.CreateLayerSet;
                While Expected <> '' Do
                Begin
                    SemiPos := Pos(';', Expected);
                    If SemiPos = 0 Then SemiPos := Length(Expected) + 1;
                    Name := Copy(Expected, 1, SemiPos - 1);
                    Expected := Copy(Expected, SemiPos + 1, Length(Expected));
                    Got := eNoLayer;
                    Try Got := ResolveLayerId(Board, Name); Except Got := eNoLayer; End;
                    If (Got <> eNoLayer) And (LayerDisplayName(Got) = Name) Then
                    Begin
                        Several.Include(Got);
                        Inc(InSet);
                    End
                    Else
                    Begin
                        { A name that does not round-trip: walk everything. }
                        InSet := 0;
                        Break;
                    End;
                End;
            End;
        End;
    End;
    { The legacy set stops at Mechanical16: a layer past it gets a V7 set  }
    { of its own, as the layout model's copper read does (issue #155).     }
    If (OnLayer = eNoLayer) And (InSet > 0) Then
        Iter.AddFilter_IPCB_LayerSet(Several)
    Else If OnLayer = eNoLayer Then
        Iter.AddFilter_IPCB_LayerSet(LayerSet.AllLayers)
    Else If GetLayerString(OnLayer) = 'Unknown' Then
    Begin
        OneLayer := LayerSet.CreateLayerSet;
        OneLayer.Include(OnLayer);
        Iter.AddFilter_IPCB_LayerSet(OneLayer);
    End
    Else
        Iter.AddFilter_LayerSet(MkSet(OnLayer));
    Iter.AddFilter_Method(eProcessAll);
End;

Function FilterExactValue(FilterStr : String; Prop : String; Var Value : String) : Boolean;
Var
    Remaining, Condition : String;
    PipePos, EqPos : Integer;
Begin
    Result := False;
    Value := '';
    Remaining := FilterStr;
    While Remaining <> '' Do
    Begin
        PipePos := Pos('|', Remaining);
        If PipePos > 0 Then
        Begin
            Condition := Copy(Remaining, 1, PipePos - 1);
            Remaining := Copy(Remaining, PipePos + 1, Length(Remaining));
        End
        Else Begin Condition := Remaining; Remaining := ''; End;
        EqPos := FilterOpPos(Condition);
        If (EqPos > 1) And (FilterOpText(Condition) = '=') Then
            If Copy(Condition, 1, EqPos - 1) = Prop Then
            Begin
                Value := Copy(Condition, EqPos + 1, Length(Condition));
                Result := True;
                Exit;
            End;
    End;
End;

Function PCBStillCollecting(Matches : TInterfaceList; Limit : Integer) : Boolean;
Begin
    Result := (Limit <= 0) Or (Matches.Count < Limit);
End;

Procedure PCBKeepMatch(Obj : IPCB_Primitive; FilterStr : String;
    Matches : TInterfaceList; Seen : TStringList);
Var
    Key : String;
Begin
    If Not MatchesFilterPCB(Obj, FilterStr) Then Exit;
    Key := IntToStr(Obj.I_ObjectAddress);
    If Seen.IndexOf(Key) >= 0 Then Exit;
    Seen.Add(Key);
    Matches.Add(Obj);
End;

Procedure CollectPCBMatches(Board : IPCB_Board; ObjTypeInt : Integer;
    FilterStr : String; Limit : Integer; Matches : TInterfaceList);
Var
    Iterator : IPCB_BoardIterator;
    Spatial : IPCB_SpatialIterator;
    Group : IPCB_GroupIterator;
    Obj : IPCB_Primitive;
    Owner : IPCB_Polygon;
    Net : IPCB_Net;
    Comp : IPCB_Component;
    Seen : TStringList;
    Wanted, Value, BadLayer : String;
    HasX, HasY, IsPrimitive : Boolean;
    X, Y, Lo, Hi, Margin : TCoord;
    Found : Integer;
Begin
    FilterStr := CanonicalLayerFilter(Board, FilterStr, BadLayer);
    Seen := TStringList.Create;
    Try
        Seen.Sorted := True;
        IsPrimitive := (ObjTypeInt = eTrackObject) Or (ObjTypeInt = eArcObject)
            Or (ObjTypeInt = eViaObject) Or (ObjTypeInt = ePadObject)
            Or (ObjTypeInt = eFillObject) Or (ObjTypeInt = eRegionObject)
            Or (ObjTypeInt = eTextObject);

        If (FilterExactValue(FilterStr, 'Net', Wanted) Or FilterExactValue(FilterStr, 'Net.Name', Wanted))
            And (Wanted <> '') And IsPrimitive And (ObjTypeInt <> eTextObject) Then
        Begin
            Iterator := Board.BoardIterator_Create;
            Try
                Iterator.AddFilter_ObjectSet(MkSet(eNetObject));
                Iterator.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
                Iterator.AddFilter_Method(eProcessAll);
                Net := Iterator.FirstPCBObject;
                While (Net <> Nil) And PCBStillCollecting(Matches, Limit) Do
                Begin
                    If Net.Name = Wanted Then
                    Begin
                        Group := Net.GroupIterator_Create;
                        Try
                            Group.AddFilter_ObjectSet(MkSet(ObjTypeInt));
                            Group.AddFilter_AllLayers;
                            Obj := Group.FirstPCBObject;
                            While (Obj <> Nil) And PCBStillCollecting(Matches, Limit) Do
                            Begin
                                PCBKeepMatch(Obj, FilterStr, Matches, Seen);
                                Obj := Group.NextPCBObject;
                            End;
                        Finally
                            Net.GroupIterator_Destroy(Group);
                        End;
                    End;
                    Net := Iterator.NextPCBObject;
                End;
            Finally
                Board.BoardIterator_Destroy(Iterator);
            End;
            Iterator := Board.BoardIterator_Create;
            Try
                Iterator.AddFilter_ObjectSet(MkSet(ePolyObject));
                Iterator.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
                Iterator.AddFilter_Method(eProcessAll);
                Owner := Iterator.FirstPCBObject;
                While (Owner <> Nil) And PCBStillCollecting(Matches, Limit) Do
                Begin
                    Value := '';
                    Net := Owner.Net;
                    If Net <> Nil Then Value := Net.Name;
                    If Value = Wanted Then
                    Begin
                        Group := Owner.GroupIterator_Create;
                        Try
                            Group.AddFilter_ObjectSet(MkSet(ObjTypeInt));
                            Obj := Group.FirstPCBObject;
                            While (Obj <> Nil) And PCBStillCollecting(Matches, Limit) Do
                            Begin
                                PCBKeepMatch(Obj, FilterStr, Matches, Seen);
                                Obj := Group.NextPCBObject;
                            End;
                        Finally
                            Owner.GroupIterator_Destroy(Group);
                        End;
                    End;
                    Owner := Iterator.NextPCBObject;
                End;
            Finally
                Board.BoardIterator_Destroy(Iterator);
            End;
            Exit;
        End;

        { Not for texts: a component's designator and comment are not in   }
        { its group, while the Component getter names their component      }
        { (MEASURED: U4 3 texts, its group 1).                               }
        If FilterExactValue(FilterStr, 'Component', Wanted) And (Wanted <> '')
            And (ObjTypeInt <> eComponentObject) And (ObjTypeInt <> eTextObject) Then
        Begin
            Iterator := Board.BoardIterator_Create;
            Try
                Iterator.AddFilter_ObjectSet(MkSet(eComponentObject));
                Iterator.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
                Iterator.AddFilter_Method(eProcessAll);
                Comp := Iterator.FirstPCBObject;
                While (Comp <> Nil) And PCBStillCollecting(Matches, Limit) Do
                Begin
                    If Comp.Name.Text = Wanted Then
                    Begin
                        Group := Comp.GroupIterator_Create;
                        Try
                            Group.AddFilter_ObjectSet(MkSet(ObjTypeInt));
                            Obj := Group.FirstPCBObject;
                            While (Obj <> Nil) And PCBStillCollecting(Matches, Limit) Do
                            Begin
                                PCBKeepMatch(Obj, FilterStr, Matches, Seen);
                                Obj := Group.NextPCBObject;
                            End;
                        Finally
                            Comp.GroupIterator_Destroy(Group);
                        End;
                    End;
                    Comp := Iterator.NextPCBObject;
                End;
            Finally
                Board.BoardIterator_Destroy(Iterator);
            End;
            Exit;
        End;

        HasX := False; HasY := False; X := 0; Y := 0;
        If IsPrimitive Then
        Begin
            If FilterExactValue(FilterStr, 'BoundsLeft', Value) Or FilterExactValue(FilterStr, 'BoundsRight', Value)
                Or FilterExactValue(FilterStr, 'X1', Value) Or FilterExactValue(FilterStr, 'X2', Value) Then
            Begin
                HasX := True;
                X := MilsToCoordF(StrToFloatDef(Value, 0));
            End;
            If FilterExactValue(FilterStr, 'BoundsBottom', Value) Or FilterExactValue(FilterStr, 'BoundsTop', Value)
                Or FilterExactValue(FilterStr, 'Y1', Value) Or FilterExactValue(FilterStr, 'Y2', Value) Then
            Begin
                HasY := True;
                Y := MilsToCoordF(StrToFloatDef(Value, 0));
            End;
        End;
        If HasX Or HasY Then
        Begin
            { One mil round the point: the filter compares printed values.   }
            { A via or pad is searched 100 mil round it. MEASURED on AD 26.11 }
            { on a board just opened: every via whose mask comes from the     }
            { rules is indexed by a box 16 mil per side narrower than the     }
            { Bounds the getters print, and a search by those Bounds found    }
            { none of its 279 vias.                                           }
            Margin := MilsToCoordF(1);
            If (ObjTypeInt = eViaObject) Or (ObjTypeInt = ePadObject) Then
                Margin := MilsToCoordF(100);
            Lo := MilsToCoordF(-200000);
            Hi := MilsToCoordF(200000);
            Found := Matches.Count;
            { Every layer: a spatial search narrowed to TopLayer left out    }
            { the SMD pads on it (MEASURED); the filter checks Layer anyway. }
            Spatial := Board.SpatialIterator_Create;
            Try
                Spatial.AddFilter_ObjectSet(MkSet(ObjTypeInt));
                Spatial.AddFilter_IPCB_LayerSet(LayerSet.AllLayers);
                If HasX And HasY Then
                    Spatial.AddFilter_Area(X - Margin, Y - Margin, X + Margin, Y + Margin)
                Else If HasX Then
                    Spatial.AddFilter_Area(X - Margin, Lo, X + Margin, Hi)
                Else
                    Spatial.AddFilter_Area(Lo, Y - Margin, Hi, Y + Margin);
                Obj := Spatial.FirstPCBObject;
                While (Obj <> Nil) And PCBStillCollecting(Matches, Limit) Do
                Begin
                    PCBKeepMatch(Obj, FilterStr, Matches, Seen);
                    Obj := Spatial.NextPCBObject;
                End;
            Finally
                Board.SpatialIterator_Destroy(Spatial);
            End;
            { For a via or pad the index is a shortcut, not the last word:    }
            { when it hands out no match, the board walk below decides, so    }
            { one the index holds by some other box is still found. Every     }
            { other primitive is indexed by exactly the box its getters print }
            { (audit.find_stale_read_paths, MEASURED on a board just opened), }
            { and obj_modify keeps it so; walking for them on every miss cost }
            { 10 s on a 1817-track board.                                     }
            If Matches.Count > Found Then Exit;
            If (ObjTypeInt <> eViaObject) And (ObjTypeInt <> ePadObject) Then Exit;
        End;

        Iterator := Board.BoardIterator_Create;
        Try
            Iterator.AddFilter_ObjectSet(MkSet(ObjTypeInt));
            NarrowPCBWalk(Board, Iterator, FilterStr);
            Obj := Iterator.FirstPCBObject;
            While (Obj <> Nil) And PCBStillCollecting(Matches, Limit) Do
            Begin
                If MatchesFilterPCB(Obj, FilterStr) Then Matches.Add(Obj);
                Obj := Iterator.NextPCBObject;
            End;
        Finally
            Board.BoardIterator_Destroy(Iterator);
        End;
    Finally
        Seen.Free;
    End;
End;
