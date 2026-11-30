"""Rebuild the current implementation diagram; optional resvg_py creates PNG."""
from html import escape
from pathlib import Path

out = Path(__file__).parent
s = ['<svg xmlns="http://www.w3.org/2000/svg" width="3200" height="2200" viewBox="0 0 1600 1100">',
     '<rect width="1600" height="1100" fill="#102333"/>',
     '<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10" fill="#8acbc9"/></marker></defs>']


def text(x, y, value, size=22, color="#e9f5f5"):
    s.append(f'<text x="{x}" y="{y}" fill="{color}" font-family="Arial,sans-serif" font-size="{size}">{escape(value)}</text>')


def box(x, y, w, title, lines, color="#194b59"):
    s.append(f'<rect x="{x}" y="{y}" width="{w}" height="140" rx="14" fill="{color}" stroke="#527987"/>')
    text(x+20, y+36, title, 27)
    for i, line in enumerate(lines):
        text(x+20, y+70+i*27, line, 20, "#bdd9df")


def edge(points, both=False):
    s.append('<polyline points="'+points+'" fill="none" stroke="#8acbc9" stroke-width="3" marker-end="url(#a)"'+(' marker-start="url(#a)"' if both else '')+'/>')


text(50, 65, "Jarvis / Workbench — Current Implementation", 42)
text(50, 105, "Voice, inventory and simulated arm completion | 2026-11-30", 24, "#a6c4cc")
box(50, 155, 435, "Control Room", ["Admin 8765 · Jarvis 8767 · 3D 8768", "Node controls, scores and task trace", "A / B / C and delivery-zone map"])
box(575, 155, 435, "Jarvis Voice Worker", ["WSL or Windows WASAPI input", "Wake word + Qwen3-ASR", "Recognized turn text"])
box(1100, 155, 450, "Turn Identity", ["Manual user or speaker profile", "Inventory validates mapped users", "U_A / U_B / U_C"])
box(50, 380, 435, "VoiceLoop / Windows TTS", ["Progress updates and final response", "Jarvis can interrupt playback", "Use the 3D control page to stop motion"])
box(575, 380, 435, "workbench_chat / Jarvis", ["Session memory and tool validation", "chat_arm dispatches items in order", "Waits for arm and database results"])
box(1100, 380, 450, "Ollama / Qwen3.5-4B", ["Multi-turn conversation", "Structured inventory and action tools", "Streaming replies"])
box(50, 625, 435, "Legacy Dispatch", ["Single-turn Agent or normal mode", "arm/command: place_object", "or return_object"], "#344553")
box(575, 625, 435, "workbench_state", ["Inventory Service and task planning", "arm_tracking checks milestones", "Publishes committed receipts"])
box(1100, 625, 450, "workbench_arm_sim", ["Arm v1 handover, events and state", "3D workspace, stop and recovery", "Simulated motion and verification"], "#694c2f")
box(575, 850, 435, "SQLite / Workbench", ["Objects, owners, current locations", "Home slots and user storage zones", "Durable arm_receipts"])
box(1100, 850, 450, "Workbench Locations", ["Rear: A / B / C, multiple objects", "Center: worktop", "Delivery: left, front and right"], "#344553")
edge('485,230 530,230 530,410 575,410')
edge('795,295 795,380'); text(812,341,"Turn text",19)
edge('1100,265 1055,265 1055,323 940,323 940,380')
edge('575,458 485,458'); text(494,445,"TTS",18)
edge('1010,440 1100,440', True); text(1025,424,"HTTP",18)
edge('707,520 707,625', True); text(592,579,"Inventory",19)
edge('875,625 875,520'); text(899,579,"DB receipt",19)
edge('1010,496 1058,496 1058,645 1100,645'); text(1080,608,"Arm v1 command",19)
edge('1100,704 1010,704'); text(1020,690,"Events",17)
edge('795,765 795,850', True); text(814,807,"Commit",19)
text(50,1045,"Simulation writes confirmed placements to SQLite and returns a database receipt to Jarvis.",23)
text(50,1080,"Hardware integration and on-site speaker validation are pending.",21,"#efc68a")
s.append('</svg>')
svg = ''.join(s)
(out/'JARVIS_ARCHITECTURE.svg').write_text(svg, encoding='utf-8')
try:
    import resvg_py
except ImportError:
    print('SVG ready; install resvg-py to render PNG')
else:
    (out/'JARVIS_ARCHITECTURE.png').write_bytes(resvg_py.svg_to_bytes(svg_string=svg))
