{ SPDX-License-Identifier: Apache-2.0 }
{ Copyright (c) 2026 George Saliba <george.saliba@salitronic.com>       }
{ Copyright (c) 2026 Vincent Himpe <vincent.himpe@gmail.com>            }
{ Modified by eda-ai-agent contributors for the Altium-only bridge. }

Function EdaAiRows(Command, Params, RequestId : String) : String;
Var
    Kind : String;
Begin
    RowsProfStart(Params);
    Kind := ExtractJsonValue(Params, 'kind');
    Result := BuildErrorResponse(RequestId, 'BAD_KIND', 'Unsupported PCB row operation');
    If ExtractJsonValue(Params, 'doc') <> 'pcb' Then Exit;
    If (ExtractJsonValue(Params, 'rows_file') <> '') Or (ExtractJsonValue(Params, 'table_file') <> '') Then Exit;
    If Command = 'rows.read_rows' Then
    Begin
        Case Kind Of
            'track': Result := RowsPcbTrackRead(Params, RequestId);
            'arc': Result := RowsPcbArcRead(Params, RequestId);
            'via': Result := RowsPcbViaRead(Params, RequestId);
            'text': Result := RowsPcbRead('text', Params, RequestId);
        End;
    End;
    If (Command = 'rows.write_rows') And (Kind = 'via') Then
    Begin
        If (ExtractJsonValue(Params, 'verify') = 'true') And (ExtractJsonValue(Params, 'undo') = 'true') Then
            Result := RowsPcbViaWrite(Params, RequestId);
        Exit;
    End;
    If (Kind <> 'track') And (Kind <> 'arc') Then Exit;
    If Command = 'rows.create_rows' Then Result := RowsPcbCreate(Kind, Params, RequestId);
    If Command = 'rows.write_rows' Then
    Begin
        If (ExtractJsonValue(Params, 'verify') <> 'true') Or (ExtractJsonValue(Params, 'undo') <> 'true') Then Exit;
        If Kind = 'track' Then Result := RowsPcbTrackWrite(Params, RequestId)
        Else Result := RowsPcbArcWrite(Params, RequestId);
    End;
    If Command = 'rows.delete_rows' Then
    Begin
        If (ExtractJsonValue(Params, 'where') = '') Or (ExtractJsonValue(Params, 'all') <> '') Then Exit;
        Result := RowsPcbDelete(Kind, Params, RequestId);
    End;
End;

Function EdaAiAllowed(Command : String) : Boolean;
Begin
    Result := (Command = 'application.claim_document')
        Or (Command = 'application.close_document')
        Or (Command = 'application.document_owners')
        Or (Command = 'application.exit_active_command')
        Or (Command = 'application.get_active_document')
        Or (Command = 'application.get_edited_documents')
        Or (Command = 'application.get_open_documents')
        Or (Command = 'application.ping')
        Or (Command = 'application.release_document')
        Or (Command = 'application.run_process')
        Or (Command = 'application.save_document')
        Or (Command = 'application.set_active_document')
        Or (Command = 'pcb.connected_copper')
        Or (Command = 'pcb.find_dominant_rule')
        Or (Command = 'pcb.focus_board')
        Or (Command = 'pcb.get_design_rules')
        Or (Command = 'pcb.get_diff_pair_rules')
        Or (Command = 'pcb.get_differential_pairs')
        Or (Command = 'pcb.get_drill_pairs')
        Or (Command = 'pcb.get_layer_stackup')
        Or (Command = 'pcb.get_layout_model')
        Or (Command = 'pcb.get_room_rules')
        Or (Command = 'pcb.get_rule_properties')
        Or (Command = 'pcb.get_unrouted_nets')
        Or (Command = 'pcb.layer_info')
        Or (Command = 'pcb.place_vias')
        Or (Command = 'pcb.run_drc')
        Or (Command = 'pcb.save_copy_as')
        Or (Command = 'rows.create_rows')
        Or (Command = 'rows.delete_rows')
        Or (Command = 'rows.read_rows')
        Or (Command = 'rows.write_rows');
End;

Function EdaAiWrites(Command : String) : Boolean;
Begin
    Result := (Command = 'application.claim_document')
        Or (Command = 'application.close_document')
        Or (Command = 'application.exit_active_command')
        Or (Command = 'application.release_document')
        Or (Command = 'application.run_process')
        Or (Command = 'application.save_document')
        Or (Command = 'application.set_active_document')
        Or (Command = 'pcb.focus_board')
        Or (Command = 'pcb.get_unrouted_nets')
        Or (Command = 'pcb.place_vias')
        Or (Command = 'pcb.run_drc')
        Or (Command = 'pcb.save_copy_as')
        Or (Command = 'rows.create_rows')
        Or (Command = 'rows.delete_rows')
        Or (Command = 'rows.write_rows');
End;

Function EdaAiDispatch(Command, Params, RequestId : String) : String;
Begin
    Case Command Of
        'application.claim_document': Result := App_ClaimDocument(Params, RequestId);
        'application.close_document': Result := App_CloseDocument(Params, RequestId);
        'application.document_owners': Result := App_DocumentOwners(RequestId);
        'application.exit_active_command': Result := App_ExitActiveCommand(RequestId);
        'application.get_active_document': Result := App_GetActiveDocument(RequestId);
        'application.get_edited_documents': Result := App_GetEditedDocuments(Params, RequestId);
        'application.get_open_documents': Result := App_GetOpenDocuments(RequestId);
        'application.ping': Result := App_Ping(RequestId);
        'application.release_document': Result := App_ReleaseDocument(Params, RequestId);
        'application.run_process': Result := App_RunProcess(Params, RequestId);
        'application.save_document': Result := App_SaveDocument(Params, RequestId);
        'application.set_active_document': Result := App_SetActiveDocument(Params, RequestId);
        'pcb.connected_copper': Result := PCB_ConnectedCopper(Params, RequestId);
        'pcb.find_dominant_rule': Result := PCB_FindDominantRule(Params, RequestId);
        'pcb.focus_board': Result := PCB_FocusBoard(Params, RequestId);
        'pcb.get_design_rules': Result := PCB_GetDesignRules(Params, RequestId);
        'pcb.get_diff_pair_rules': Result := PCB_GetDiffPairRules(Params, RequestId);
        'pcb.get_differential_pairs': Result := PCB_GetDifferentialPairs(Params, RequestId);
        'pcb.get_drill_pairs': Result := PCB_GetDrillPairs(Params, RequestId);
        'pcb.get_layer_stackup': Result := PCB_GetLayerStackup(Params, RequestId);
        'pcb.get_layout_model': Result := PCB_GetLayoutModel(Params, RequestId);
        'pcb.get_room_rules': Result := PCB_GetRoomRules(Params, RequestId);
        'pcb.get_rule_properties': Result := PCB_GetRuleProperties(Params, RequestId);
        'pcb.get_unrouted_nets': Result := PCB_GetUnroutedNets(Params, RequestId);
        'pcb.layer_info': Result := PCB_LayerInfo(Params, RequestId);
        'pcb.place_vias': Result := PCB_PlaceVias(Params, RequestId);
        'pcb.run_drc': Result := PCB_RunDRC(Params, RequestId);
        'pcb.save_copy_as': Result := PCB_SaveCopyAs(Params, RequestId);
        'rows.create_rows': Result := EdaAiRows(Command, Params, RequestId);
        'rows.delete_rows': Result := EdaAiRows(Command, Params, RequestId);
        'rows.read_rows': Result := EdaAiRows(Command, Params, RequestId);
        'rows.write_rows': Result := EdaAiRows(Command, Params, RequestId);
    Else
        Result := BuildErrorResponse(RequestId, 'NATIVE_VERB_DENIED', 'Unknown bridge command');
    End;
End;
