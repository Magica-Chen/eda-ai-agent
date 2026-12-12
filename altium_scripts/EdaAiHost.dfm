object EdaAiHost: TEdaAiHost
  Hint = 'Modified for the eda-ai-agent Altium bridge from the Apache-2.0 script form.'
  Caption = 'EDA AI Agent Altium'
  ClientWidth = 320
  ClientHeight = 45
  Position = poScreenCenter
  OnClose = EdaAiClose
  object EdaAiPoll: TTimer
    Enabled = False
    Interval = 50
    OnTimer = EdaAiPollTimer
  end
end
