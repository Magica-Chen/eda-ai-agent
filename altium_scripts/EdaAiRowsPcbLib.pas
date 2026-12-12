{ SPDX-License-Identifier: Apache-2.0 }
{ Copyright (c) 2026 George Saliba <george.saliba@salitronic.com>       }
{ Copyright (c) 2026 Vincent Himpe <vincent.himpe@gmail.com>            }
{ Modified by eda-ai-agent contributors for the Altium-only bridge. }

Function RowsTrackLength(Track : IPCB_Track) : Double;
Var
    DX, DY : Double;
Begin
    DX := Track.X2 - Track.X1;
    DY := Track.Y2 - Track.Y1;
    Result := Sqrt(DX * DX + DY * DY);
End;
