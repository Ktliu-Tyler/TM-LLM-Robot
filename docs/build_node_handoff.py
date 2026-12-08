"""Historical handoff draft with a pointer to the maintained interface records."""
from pathlib import Path
import html
import json
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CORE = ROOT / 'src/project_a_llm/project_a_llm/chat_core.py'
TOOLS = runpy.run_path(str(CORE))['TOOLS']


def esc(value):
    return html.escape(str(value))


def code(value, language='json'):
    text = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) if language == 'json' else value
    return f'<div class="code"><span>{language}</span><pre><code class="language-{language}">{esc(text)}</code></pre></div>'


def table(headers, rows):
    return '<div class="table-wrap"><table><thead><tr>' + ''.join('<th>'+x+'</th>' for x in headers) + '</tr></thead><tbody>' + ''.join('<tr>'+''.join('<td>'+str(v)+'</td>' for v in row)+'</tr>' for row in rows) + '</tbody></table></div>'


def section(key, title, content):
    return f'<section id="{key}"><h2>{title}</h2>{content}</section>'


def p(text, kind=''):
    return f'<p class="{kind}">{text}</p>'


CSS = '''
:root{--ink:#172b46;--muted:#51637b;--line:#dbe3ec;--teal:#087e8b;--bg:#f3f6fa}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.75 "Segoe UI","Microsoft JhengHei",sans-serif}header{background:#10263e;color:white;padding:48px max(28px,calc((100vw - 1160px)/2));border-bottom:7px solid #27b7b0}header .eyebrow{color:#8ee2da;font-size:13px;letter-spacing:2px}h1{font-size:34px;line-height:1.4;margin:12px 0}header p{max-width:960px;color:#dce7f3}main{max-width:1220px;margin:auto;padding:30px}nav{background:#fff;border:1px solid var(--line);padding:18px 24px;border-radius:12px;display:flex;flex-wrap:wrap;gap:8px 20px}a{color:#087584;text-decoration:none}a:hover{text-decoration:underline}section{background:white;padding:28px 32px;margin:24px 0;border:1px solid var(--line);border-radius:12px;scroll-margin-top:16px}h2{font-size:25px;margin:0 0 20px;border-bottom:2px solid #dceeea;padding-bottom:12px}h3{font-size:19px;margin:28px 0 12px;color:#087584}h4{font-size:17px}p{margin:12px 0}li{margin:7px 0}.note{background:#eaf5f4;border-left:4px solid #159b95;padding:14px 18px}.warn{background:#fff5e6;border-left:4px solid #d89422;padding:14px 18px}.table-wrap{overflow:auto}table{border-collapse:collapse;width:100%;font-size:14px;margin:16px 0}th,td{text-align:left;vertical-align:top;border:1px solid var(--line);padding:10px 12px;overflow-wrap:anywhere}th{background:#eaf0f6;font-weight:700}tr:nth-child(even) td{background:#f8fafc}code{font-family:Consolas,"Microsoft JhengHei",monospace;font-size:.91em;overflow-wrap:anywhere}p code,td code,li code{background:#eef3f7;padding:1px 4px;border-radius:3px}.code{background:#12263d;border-radius:8px;overflow:hidden;margin:14px 0}.code>span{display:block;color:#90cbc9;font-size:12px;padding:6px 16px;background:#19334e}pre{color:#e8f0fa;margin:0;padding:16px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.6}pre code{font-size:13px}.diagram{border:1px solid #dce5ef;border-radius:10px;background:#fbfdff;padding:12px;overflow:auto}.diagram svg{width:100%;min-width:850px;display:block;height:auto}.caption{color:var(--muted);font-size:14px}.pill{display:inline-block;padding:2px 9px;border-radius:20px;background:#e6f4f1;color:#09746d;font-size:13px}.actions{display:flex;gap:16px;align-items:center;flex-wrap:wrap}button{font:inherit;border:1px solid #65788d;color:white;background:transparent;border-radius:6px;padding:6px 15px;cursor:pointer}details{border:1px solid var(--line);padding:12px;margin:14px 0;border-radius:6px}summary{cursor:pointer;font-weight:600}footer{text-align:center;color:var(--muted);padding:15px 0 35px;font-size:13px}.steps{counter-reset:step}.steps p{padding-left:40px;position:relative}.steps p:before{counter-increment:step;content:counter(step);position:absolute;left:0;top:2px;background:#087e8b;color:white;border-radius:50%;width:26px;height:26px;line-height:26px;text-align:center}.grid{display:grid;grid-template-columns:1fr 1fr;gap:18px}.card{background:#f2f6fa;padding:16px;border-radius:8px}.card h3{margin:0 0 8px}
@media(max-width:760px){main{padding:12px}section{padding:20px 16px}header{padding:28px 20px}h1{font-size:27px}.grid{grid-template-columns:1fr}}
@media print{@page{size:A4;margin:14mm}body{background:white;font-size:10pt}header{padding:12px;background:white;color:#172b46;border-bottom:3px solid #087e8b}header p,header .eyebrow{color:#51637b}h1{font-size:24pt}main{padding:0;max-width:none}nav,.actions{display:none}section{border:0;padding:12px 0;margin:12px 0;break-inside:auto}h2,h3,h4{break-after:avoid}.code,table,.diagram{break-inside:avoid}.diagram svg{min-width:0}table{font-size:8pt}pre code{font-size:8pt}.code{background:#edf2f6}pre{color:#172b46}.code>span{background:#e3eaf1;color:#172b46}a{color:inherit}details{display:block}footer{font-size:8pt}}
'''


def page(title, subtitle, sections, other, other_title):
    nav = ''.join(f'<a href="#{key}">{esc(name)}</a>' for key, name, _ in sections)
    return '<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>' + esc(title) + '</title><style>' + CSS + '</style></head><body><header><div class="eyebrow">PROJECT A · INTEGRATION HANDOFF · 2026-11-23</div><h1>' + title + '</h1><p>' + subtitle + '</p><div class="actions"><button onclick="window.print()">列印／另存 PDF</button><a style="color:#8ee2da" href="'+other+'">'+other_title+'</a><span class="pill">離線單檔 · 圖與樣式已內嵌</span></div></header><main><nav>'+nav+'</nav>'+''.join(section(*s) for s in sections)+'</main><footer>Project A · Ubuntu-D / ROS 2 Humble · 本機程式介面快照 2026-11-23</footer></body></html>'


def diagram_start(width, height, title):
    return f'''<div class="diagram"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="{esc(title)}"><title>{esc(title)}</title><defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#52718a"/></marker></defs><style>text{{font-family:'Microsoft JhengHei','Segoe UI',sans-serif;fill:#172b46}}.edge{{fill:none;stroke:#52718a;stroke-width:2;marker-end:url(#arrow)}}.label{{font-size:14px;fill:#36576c;paint-order:stroke;stroke:#fbfdff;stroke-width:5px;stroke-linejoin:round}}</style>'''


def box(x, y, w, h, title, lines, kind='normal'):
    fill, stroke = {'normal':('#edf6fb','#7cacc3'), 'mock':('#fff6e5','#d6a248'), 'external':('#f5f0fc','#b29ac9'), 'core':('#e7f5f0','#5aa78d')}[kind]
    result = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{fill}" stroke="{stroke}" stroke-width="2"/><text x="{x+16}" y="{y+29}" font-size="19" font-weight="700">{esc(title)}</text>'
    for i, line in enumerate(lines):
        result += f'<text x="{x+16}" y="{y+55+i*23}" font-size="15">{esc(line)}</text>'
    return result


def edge(path, label='', x=0, y=0, dashed=False):
    return f'<path class="edge" d="{path}"'+(' stroke-dasharray="7 5"' if dashed else '')+'/>'+(f'<text class="label" x="{x}" y="{y}">{esc(label)}</text>' if label else '')


def main_diagram():
    s = diagram_start(1420, 900, '業務節點與資料流，連線代號對照下表')
    for x, label in [(30,'輸入與身分'),(535,'對話與規劃'),(1050,'資料與輸出')]:
        s += f'<text x="{x}" y="32" font-size="21" font-weight="700">{label}</text>'
    s += box(30,80,300,125,'mock_speaker_identity',['模擬 user ID、位置、方位角','每 0.5 秒更新；有效期 3 秒','不收音、不做真正聲紋辨識'],'mock')
    s += box(30,300,300,125,'workbench_microphone',['獨立 ROS ASR 節點','錄音／WAV → 繁體中文字','Qwen3-ASR-1.7B'])
    s += box(30,520,300,125,'workbench_mock_speech',['管理頁測試文字轉送','test/utterance → agent/input','不執行音訊辨識'],'mock')
    s += box(535,80,330,195,'workbench_chat',['新版連續對話 Agent（主路徑）','整合文字＋可選聲紋資訊','會話歷史／工具驗證／任務派送','HTTP :8767、trace、結果回傳','內含 VoiceLoop 與音訊子程序'],'core')
    s += box(535,400,330,150,'workbench_agent',['舊版單次指令 Agent（替代路徑）','不訂閱 speaker/identity','與 chat 擇一使用','結構化解讀 → Inventory'])
    s += box(535,710,330,125,'Ollama / Qwen',['HTTP :11434/api/chat','chat：qwen3.5:4b（預設）','agent：qwen3:4b（預設）'],'external')
    s += box(1050,80,335,150,'workbench_state',['Inventory Service 與規則檢查','SQLite 持久資料／狀態快照','一般：回傳搬運 tasks','模擬：交易內更新登記位置'],'core')
    s += box(1050,330,335,125,'外部手臂執行器 · 待接',['訂閱 arm/command','place_object / return_object','尚無完成／失敗回報介面'],'external')
    s += box(1050,540,335,125,'workbench_speaker',['訂閱 speech/command','Windows 中文 TTS','Jarvis 內部播放不走此節點'])
    s += box(1050,750,335,100,'結果與追蹤消費端',['admin／外部訂閱者','agent/result；chat/trace'])
    s += edge('M330 142 H535','① 身分觀測',365,128)
    s += edge('M330 355 H420 V215 H535','② 文字輸入',346,340)
    s += edge('M420 355 V455 H535','② 同一 Topic',428,440)
    s += edge('M330 582 H420 V355','②',354,565)
    s += edge('M865 125 H1050','③ Inventory',900,110)
    s += edge('M1050 194 H865','③ 回覆',920,215)
    s += edge('M865 445 H965 V240 H1215 V230','③ 舊版也呼叫',970,275)
    s += edge('M865 245 H915 V375 H1050','④',927,360)
    s += edge('M865 475 H940 V422 H1050','④',970,412)
    s += edge('M865 260 H890 V580 H1050','⑤ ROS 輸入回覆',895,565)
    s += edge('M865 505 H920 V625 H1050','⑤',950,615)
    s += edge('M865 273 H878 V790 H1050','⑥ 結果／trace',890,775)
    s += edge('M865 535 H905 V830 H1050','⑥ 結果',925,820)
    s += edge('M535 245 H480 V755 H535','⑦ HTTP',403,680)
    s += edge('M700 550 V710','⑦ HTTP',712,650)
    s += '<text x="540" y="355" font-size="17" fill="#ab6b15">chat 與 agent 互斥，不可同時處理輸入</text>'
    s += '<text x="30" y="735" font-size="16">② 也接受其他 ASR／終端直接發布</text><text x="30" y="765" font-size="16">HTTP 文字與 Jarvis 內部 ASR</text><text x="30" y="790" font-size="16">直接進 chat.submit，不經 agent/input</text>'
    return s + '</svg></div>'


def management_diagram():
    s = diagram_start(1280, 455, '管理、資料庫與監控通訊')
    s += box(20,40,260,110,'Windows 瀏覽器',['控制室 :8765','內嵌 chat :8767'],'external')
    s += box(470,40,300,110,'workbench_admin',['節點程序啟停／錄音／送字','快照、結果、trace、日誌'])
    s += box(970,40,285,110,'受管理節點',['state / chat 或 agent','monitor / mock / mic / speaker'])
    s += box(20,285,260,110,'workbench_monitor',['WSLg Tk 位置監看','只訂閱快照，不下命令'])
    s += box(470,285,300,110,'workbench_state',['workbench/state 快照','transient_local / depth 1'])
    s += box(970,285,285,110,'SQLite + inventory CLI',['users / objects / locations','CLI 直接讀寫非 ROS 節點'],'external')
    s += edge('M280 95 H470','HTTP 管理 API',305,80)
    s += edge('M770 75 H970','啟停／mic stdin',790,60)
    s += edge('M970 125 H770','stdout／stderr',790,147)
    s += edge('M620 285 V150','快照',635,225)
    s += edge('M470 340 H280','快照',330,323)
    s += edge('M770 320 H970','SQLite 查詢／交易',785,304)
    s += edge('M970 370 H770','讀取登記資料',810,393)
    s += '<text x="30" y="220" font-size="16">agent/result、chat/trace、/rosout → admin（業務結果與診斷）</text>'
    return s+'</svg></div>'


def voice_diagram():
    s = diagram_start(1280, 450, 'Jarvis 內部語音流程，這些模組不是獨立 ROS 節點')
    s += box(20,40,280,120,'VoiceLoop（chat 內）',['start → waiting_wake','listen → submit → speak','最終播放可被喚醒打斷'],'core')
    s += box(500,40,310,120,'chat_audio_worker 子程序',['stdin/stdout JSON Lines','Qwen3-ASR-0.6B + KWS','parec / 16 kHz mono PCM'])
    s += box(980,40,280,120,'Windows 麥克風',['WSLg RDPSource','音訊仍在本機'],'external')
    s += box(20,285,280,110,'chat.submit → 模型',['聲紋快照＋本輪文字','依 user ID 選擇模型歷史'],'core')
    s += box(500,285,310,110,'Windows TTS → WAV',['stdin：text、path','PowerShell 合成音檔'],'external')
    s += box(980,285,280,110,'paplay → 喇叭／耳機',['本機播放可立即中斷','臨時 WAV 結束後清除'],'external')
    s += edge('M300 75 H500','wake / listen',335,59)
    s += edge('M500 130 H300','transcript / phase',317,151)
    s += edge('M980 100 H810','音訊',865,85)
    s += edge('M160 160 V285','ASR 文字',175,233)
    s += edge('M300 340 H500','最終回答',350,323)
    s += edge('M810 340 H980','WAV',875,323)
    return s+'</svg></div>'


NODE_ROWS = [
['chat','/workbench_chat','主要對話入口、每輪工具調用、可選身分融合、HTTP 監控','agent/input、speaker/identity；HTTP／內部 VoiceLoop','Inventory client；arm/command、agent/result、chat/trace；ROS 輸入時 speech/command'],
['agent','/workbench_agent','舊版單次指令解讀與派送；與 chat 擇一','agent/input','Inventory client；arm/command、speech/command、agent/result'],
['state','/workbench_state','唯一資料服務、規則檢查、搬運規劃或模擬寫入','Inventory Service request；SQLite 外部提交偵測','Inventory response；workbench/state'],
['mock_speaker','/mock_speaker_identity','模擬辨識結果；尚無真實音訊輸入','ROS 參數 user_id / location / azimuth_deg','speaker/identity，每 0.5 秒'],
['microphone','/workbench_microphone','固定時長錄音或 WAV → 繁體中文','本機音訊；Enter 或 admin stdin','agent/input；MIC_STATUS stdout'],
['mock_speech','/workbench_mock_speech','把網頁測試文字原樣轉送','test/utterance','agent/input'],
['speaker','/workbench_speaker','以 Windows 預設輸出裝置朗讀','speech/command','本機聲音與日誌；無完成 Topic'],
['monitor','/workbench_monitor','WSLg 物品位置視窗，保留最近快照','workbench/state','Tk 畫面；無業務請求'],
['admin','/workbench_admin','localhost 管理 API、子程序管理與日誌','HTTP；workbench/state、agent/result、chat/trace、/rosout','test/utterance；子程序 stdin／signals；HTTP 狀態'],
]

ARCH = []
ARCH.append(('update','2026-12-01 現行配置',
    p('現行工作台由 U_A、U_B 分別使用 A／B 區，共用工作檯和左、前、右交付區。') +
    p('chat_demo 預設啟動 3D 連動，Jarvis 透過手臂 v1 搬運，再等待 SQLite 回執。') +
    p('現行完整規格見 NODE_API_CONTRACTS.md 與 ARM_API_V1.md，實作驗收見 ARM_CHAT_INTEGRATION.md。以下各節記錄 2026-11-23 的交接草稿。')))
ARCH.append(('scope','01 架構範圍與狀態',p('目前以 <b>workbench_chat 作為連續對話主節點</b>，資料庫由 workbench_state 提供服務。獨立聲紋節點先發布模擬身分與方位，與 ASR 文字在 chat 中結合。下圖依 2026-11-23 本機工作區程式整理，包含尚未提交的修改；不代表 GitHub 分支已同步。') + p('圖中的 ROS 節點、內部 Python 模組與外部系統分開標示。實線為已實作通路；「外部手臂執行器」是已有命令契約、接收端仍待整合的邊界。聲紋只有模擬發布端，沒有實際聲音辨識。','note')))
ARCH.append(('graph','02 完整業務節點架構',main_diagram()+table(['代號','通訊介面','作用'],[
['①','/project_a/speaker/identity','user_id、位置標籤、水平角與發布時間；chat 可選擇採用。'],
['②','/project_a/agent/input','各文字輸入共用 Topic；新舊 Agent 擇一處理。'],
['③','/project_a/workbench/inventory','強型別 ROS Service；查詢、規劃、位置或規則更新。'],
['④','/project_a/arm/command','一般模式派送 object ID 與來源／目的位置；不是機器人關節／姿態命令。'],
['⑤','/project_a/speech/command','舊 Agent 及 chat 的 ROS 輸入回覆可交 speaker 朗讀。'],
['⑥','/project_a/agent/result；/project_a/chat/trace','結果用於呼叫端關聯；trace 用於觀察模型、工具與語音階段。'],
['⑦','http://127.0.0.1:11434/api/chat','本機 Qwen 推論。新 chat 串流與工具呼叫；舊 agent 結構化 JSON 解讀。']
])))
ARCH.append(('nodes','03 各節點的責任與邊界',table(['執行入口','ROS 名稱','責任','接收','發送／回覆'],NODE_ROWS)+p('所有執行入口使用 <code>ros2 run project_a_llm &lt;入口&gt;</code>。<code>chat_core</code>、<code>chat_actions</code>、<code>chat_voice</code>、<code>chat_audio_worker</code>、<code>chat_kws</code>、<code>speaker_identity</code> 是模組或子程序，不各自註冊 ROS 節點。<code>inventory</code> 與 <code>plan</code> 是 CLI；plan 輸出的 query_object 只是規劃草稿，不是已部署的 ROS API。')))
ARCH.append(('management','04 管理與狀態監控',management_diagram()+p('admin 預設提供 localhost:8765；瀏覽器內嵌頁面直接連 localhost:8767 的 chat HTTP server，admin 不代理 chat API。管理介面可啟停七種節點，但尚未加入 mock_speaker 的管理按鈕，也沒有傳入 use_speaker_identity 的選項。聲紋模式請用終端啟動。')+p('state 啟動時發布快照，服務寫入成功時更新；每秒檢查其他 SQLite 連線的提交，不是無條件每秒發布快照。監看端使用 transient_local，可在晚加入時拿到最近一筆。快照描述資料庫登記位置，不代表相機或手臂實測位置。','note')))
ARCH.append(('voice','05 兩種語音路徑',voice_diagram()+table(['路徑','如何開始','ASR 與傳遞','回覆播放'],[
['獨立 microphone','Enter、管理頁 /api/record 或 wav 參數','Qwen3-ASR-1.7B；發布 agent/input','Agent／chat 的 ROS 回覆 → speech/command → speaker'],
['Jarvis 連續對話','chat /api/voice start，喚醒或手動 wake','chat_audio_worker 預設 Qwen3-ASR-0.6B；JSON Lines 回傳文字，直接 submit','VoiceLoop → Windows 合成 WAV → paplay，可打斷最終朗讀']
])+p('Jarvis 啟用後，流程為載入 → 待喚醒 → 收音 → ASR → 模型／工具 → 最終朗讀 → 續聽。說「任務結束」或閒置約 60 秒回到待喚醒；stop 才停止語音程序。喚醒只在待機與最終朗讀階段生效，不會中止已開始的工具或手臂命令。HTTP /api/chat 的純文字回覆不自動透過 speaker 播放。')))
ARCH.append(('flows','06 查詢與執行流程',
    '<h3>查詢：我的筆在哪裡</h3><div class="steps">'+p('ASR 或測試端送入文字；若走 HTTP，先建立 session。')+p('chat 在 submit 時固定本輪 actor 與 speaker_context。啟用聲紋時取最新且不超過 3 秒的觀測；否則使用手動選人。')+p('選取該使用者歷史，模型選擇 inventory 工具；「我的」使用 person=@me。')+p('chat 驗證工具欄位，呼叫 Inventory；state 查 SQLite，回傳 objects。')+p('模型閱讀本輪資料生成回答；發布 agent/result，HTTP 呼叫端輪詢 state。語音路徑再朗讀。')+'</div>'
    '<h3>搬運：把我的筆拿到交付區</h3><div class="steps">'+p('模型提出 workbench_action / place；chat 檢查身分、物品與目的地，再呼叫 Inventory。')+p('state 驗證唯一物品、來源、儲位與 home_location 規則，建立 tasks。')+p('模擬模式：state 在同一交易更新位置、保留 home_location，發布快照；chat 不發實體手臂命令。')+p('一般模式：state 不變更位置；chat 對每筆 task 發出 arm/command，回報 dispatched，尚未確認完成。')+p('外部執行器必須先以 task_id 去重，再將位置標籤轉成實體動作。確認完成後可用 Inventory move 登記位置；目前仍需另訂正式完成／失敗回報機制。')+'</div>'
    '<h3>聲紋身分與連續對話的關聯</h3>'+p('位置方向隨文字送進模型情境，但不能直接當作機器人座標。聲紋模式依 session 內的 user ID 分開模型歷史，未知身分不讀寫個人歷史、不退回手動身分。當輪處理期間即使新觀測到來，也不更改已固定的 actor。監控頁仍顯示全部輪次，並非權限隔離。')+p('目前配對依「文字提交時最新觀測」，尚無共用音訊片段 ID；多人重疊、ASR 延遲期間換人、世界座標與距離都不在目前契約內。','warn')))
ARCH.append(('operations','07 啟動與交接順序',code('''cd /mnt/d/Robotics/project_a_ws
source /opt/ros/humble/setup.bash
colcon build --symlink-install --packages-select workbench_interfaces project_a_arm_node project_a_llm
source install/setup.bash
# 各終端使用相同 ROS_DOMAIN_ID；測試使用未占用 domain 與資料庫副本。
# 終端 1：將路徑替換為已建立的資料庫副本
ros2 run project_a_llm state --ros-args -p db_path:=/absolute/path/workbench-copy.sqlite3 -p simulate_motion:=true
# 終端 2
ros2 run project_a_llm mock_speaker --ros-args -p user_id:=U_A -p location:=front -p azimuth_deg:=30.0
# 終端 3：先停掉既有 chat／agent，避免埠與重複處理衝突
ros2 run project_a_llm chat --ros-args -p use_speaker_identity:=true
# 可選：終端 4
ros2 run project_a_llm admin
''','bash')+p('chat_demo.py 會建立資料庫副本並預設使用 ROS domain 88，但它由 admin 啟動的 chat 仍是手動選人模式。請勿把「聲紋發布端已啟動」誤認為「對話端已採用聲紋」。')+table(['交接對象','先完成的對接','驗收重點'],[
['ASR 組','agent/input 或既有 worker 協定','每句新 utterance_id；繁體文字；空句不送；了解忙碌時拒絕策略。'],
['聲紋／定位組','speaker/identity 模擬契約','3 秒時效、角度正負、未知值；真模型上線前擴充 source 與音訊對齊。'],
['LLM／會話組','chat + Inventory + identity','actor 固定、歷史隔離、未知身分、工具結果不等於物理完成。'],
['資料庫組','Inventory.srv 與 state 快照','全部 action 的欄位、交易、模式與位置規則。'],
['手臂組','arm/command','task_id 去重、標籤到座標映射、執行狀態與資料回寫協議。'],
['前端／監控組','8765 管理 API、8767 chat API、結果與 trace','分清兩個 server 與兩種 agent/result 格式；依 ID 關聯輪次。']
])))
ARCH.append(('limits','08 現行範圍與待整合項目',table(['現行具備','仍待整合'],[
['單人輪流的模擬身分／方位 Topic','真實聲紋模型、聲源定位、共同音訊區段與時間窗配對'],
['一般模式發布物件搬運命令','實體手臂接收器、座標映射、動作完成／失敗與取消介面'],
['SQLite 交易、登記位置快照、模擬搬運','視覺驗證／抓取成功判定／實體觀測回寫'],
['本機 HTTP 管理與診斷、ROS 通訊','遠端 HTTP 對外部署與身分驗證；不可直接改 host 當作可遠端連線'],
['RAM 會話記憶、最多 32 sessions','跨程序重啟的持久記憶；CONVERSATIONAL_HARNESS 提案未部署']
])+p('這份文件描述目前程式，不把英文簡報中的 Action Server、vision 或驗證節點畫成已部署服務。新功能對接前，先在第二份 API 文件核對實際輸入、輸出、錯誤與重送規則。')))

