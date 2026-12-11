# Third-party scope and provenance

No third-party source files or model weights are vendored in this starter.
The Python graph algorithms and fixture runtime were implemented for this project.
The optional Altium adapter depends on an independently installed upstream:

- salitronic/eda-agent, commit ba0a11494a9f870b0640615fe6f0758451e41467.
  The inspected bridge and copper-edit modules carry Apache-2.0 notices.
  Their source is not included here. Preserve upstream license/NOTICE/modification
  requirements when distributing that code or a modified bridge.
- Optional official MCP Python SDK dependency: inspect its resolved release and
  transitive licenses before shipping a bundled environment.
- pytest is a development/test dependency, not a core runtime dependency.

Method/workflow references, not runtime dependencies:

- chip-ai-agent/PCBRouteAgent and LGAI-Research/PCBWorld: agent planning/execution
  feedback patterns. No engine, agent source or checkpoint weights included.
- nengjiazhi-stack/jlc-pcb-layout-skill: traceable rules, verification and journaling
  practices. No numerical constraint table or standards text copied into the runtime.
- zhoushoujianwork/easyeda-agent: CLI/Skill/MCP product and verification patterns.
  No implementation files copied. Its beautify subtree has a different license
  from its MIT-licensed main project; audit individual files if later reused.

References do not certify legal compliance of a future distribution. Maintain a
resolved dependency inventory and file-level provenance as code is added. Do not
label a future bundle "GPL-free" solely because its top-level package is Apache.
No PCBWorld Engine or noncommercial pretrained checkpoints are dependencies of
the code delivered here.
