{ SPDX-License-Identifier: Apache-2.0 }
{ Copyright (c) 2026 George Saliba <george.saliba@salitronic.com>                                      }
{ Modified by eda-ai-agent contributors for the Altium-only bridge. }

Function FocusedProjectPathIs(ProjectPath : String) : Boolean;
Var
    Workspace : IWorkspace;
    Focused : IProject;
    FocusedPath : String;
Begin
    Result := False;
    If ProjectPath = '' Then Exit;
    Workspace := GetWorkspace;
    If Workspace = Nil Then Exit;
    Focused := Workspace.DM_FocusedProject;
    If Focused = Nil Then Exit;
    FocusedPath := '';
    Try FocusedPath := Focused.DM_ProjectFullPath; Except End;
    Result := UpperCase(CanonicalPathValue('path', FocusedPath))
        = UpperCase(CanonicalPathValue('path', ProjectPath));
End;
