export const REPO = "https://github.com/zhangdongming0607/garmin-coach-mcp"
export const STARGAZERS = `${REPO}/stargazers`

export const DOCS = {
  install: `${REPO}/blob/main/docs/INSTALL.md`,
  metrics: `${REPO}/blob/main/docs/METRICS.md`,
  calibration: `${REPO}/issues/new?template=calibration.yml`,
  clientReport: `${REPO}/issues/new?template=client.yml`,
  issues: `${REPO}/issues`,
}

export type Tier = "garmin" | "computed" | "derived"

export const TIERS: Record<Tier, { label: string; dot: string; title: string; text: string; examples: string[] }> = {
  garmin: {
    label: "garmin",
    dot: "bg-sky-500",
    title: "佳明原样",
    text: "官方 API 原样返回，只做单位换算。",
    examples: ["活动摘要", "训练效果 TE", "单次训练负荷", "VO2max", "心率区间与设置", "手表分圈", "睡眠", "夜间 HRV", "静息心率", "压力", "身体电量", "血氧", "呼吸", "生理周期"],
  },
  computed: {
    label: "computed",
    dot: "bg-emerald-500",
    title: "精确计算",
    text: "对佳明原始数据（含 .fit 逐秒记录）的确定性计算，可复核，不是估算。",
    examples: ["移动配速", "停顿时长", "心率漂移", "每公里分段", "掉速", "自定义区间", "心率区间分布", "HRV / 静息心率基线偏离", "周跑量"],
  },
  derived: {
    label: "derived",
    dot: "bg-amber-500",
    title: "推算",
    text: "佳明 API 没开放的指标，用公开方法推算，和手表数值会不同。",
    examples: ["CTL / ATL / TSB", "ACWR", "单调性", "强度分布", "跑力 VDOT", "成绩预测", "训练配速", "今日准备度", "恢复时间"],
  },
}

export const DEMO_ROWS: { label: string; value: string; tier: Tier }[] = [
  { label: "近 7 天跑量", value: "2 次 · 18.8 km", tier: "computed" },
  { label: "佳明 VO2max", value: "51.7", tier: "garmin" },
  { label: "跑力 VDOT", value: "45.2", tier: "derived" },
  { label: "今日准备度", value: "黄灯 · 约 42 小时恢复", tier: "derived" },
]

export const ALGORITHMS: { name: string; tier: Tier; how: string; basis: string }[] = [
  { name: "移动配速 / 停顿", tier: "computed", how: ".fit 逐秒速度 < 0.8 m/s 或采样中断 > 15 秒记为停顿", basis: "—" },
  { name: "有氧解耦率（心率漂移）", tier: "computed", how: "前后半程“速度 ÷ 心率”的下降比例，< 5% 为有氧达标", basis: "Friel / TrainingPeaks" },
  { name: "训练负荷 CTL / ATL / TSB", tier: "derived", how: "每次活动按心率算 TRIMP，再做 42 天 / 7 天指数平均", basis: "Banister 1991；Coggan PMC" },
  { name: "急慢性负荷比 ACWR", tier: "derived", how: "近 7 天负荷 ÷ 近 28 天周均负荷，> 1.5 为高风险", basis: "Gabbett 2016" },
  { name: "跑力 VDOT", tier: "derived", how: "按配速和心率估算耗氧，用比赛强度的跑步做个人校准", basis: "Daniels–Gilbert；Swain 1994" },
  { name: "成绩预测 / 训练配速", tier: "derived", how: "由跑力反解 Daniels 方程", basis: "Daniels" },
  { name: "今日准备度", tier: "derived", how: "睡眠、HRV、静息心率、身体电量、负荷逐项加减分，阈值全部公开", basis: "教练经验阈值" },
  { name: "预计恢复时间", tier: "derived", how: "“最近训练 TE 分档”“负荷回落”“红灯兜底”三者取最大", basis: "教练经验 + PMC" },
]

export const PIPELINE: { title: string; text: string }[] = [
  { title: "你的手表", text: "跑步、睡眠、HRV 等数据照常同步" },
  { title: "佳明 Connect 云端", text: "佳明账号里的原始记录" },
  { title: "佳明官方 Personal API", text: "只读，用你自己生成的 Key" },
  { title: "garmin-coach（你的电脑）", text: "Python 纯函数计算，标注每个字段的来源" },
  { title: "你的 AI 助手", text: "只负责解释，一个数都不算" },
]

export const PIPELINE_NOTES = [
  "没有任何第三方服务器：数据只在佳明官方接口和你自己的电脑之间传输。",
  "工具返回的是裁剪、汇总后的紧凑 JSON，不是成千上万行原始传感器数据；这部分会发给你所用 AI 助手的模型服务商。",
]

export type ClientStatus = "tested" | "pending" | "blocked" | "untested"

export const CLIENT_STATUS: Record<ClientStatus, string> = {
  tested: "已实测",
  pending: "待测",
  blocked: "未完成",
  untested: "未测",
}

export const CLIENTS_TESTED_ON = "2026-12-08，Mac"

export const CLIENTS: { name: string; status: ClientStatus; note: string }[] = [
  { name: "WorkBuddy 5.12.3", status: "tested", note: "AI 能全程自行安装并写入 ~/.workbuddy/mcp.json，完全重启后识别 8 个工具，真实问答正确区分来源" },
  { name: "豆包工作（豆包电脑版 2.38.20）", status: "tested", note: "AI 能准备环境并给出配置，但客户端不支持导入 JSON，需在“新建自定义连接器”手动填表；本地电脑模式下真实问答正确区分来源" },
  { name: "Hermes（含微信）", status: "tested", note: "真实问答正常，识别 8 个工具" },
  { name: "Codex CLI 0.172", status: "tested", note: "真实问答正常，正确区分“推算跑力”和“佳明 VO2max”" },
  { name: "Cursor（cursor-agent 2026.12.04）", status: "tested", note: "命令行实测通过；编辑器共用同一份配置" },
  { name: "Claude Code", status: "blocked", note: "配置命令已给出，本机账号余额不足，未跑通问答" },
  { name: "Gemini CLI", status: "blocked", note: "已停止支持个人账号，无法实测" },
  { name: "Claude 桌面版、Trae 等", status: "untested", note: "支持本地 MCP，按通用 JSON 配置即可" },
]

export const HUMAN_STEPS: { title: string; time: string; text: string }[] = [
  { title: "生成佳明 API Key", time: "1 分钟", text: "登录佳明网页点“创建”，有效期选 1 年。电脑网页报 429 就用手机打开。" },
  { title: "保存 Key", time: "30 秒", text: "推荐在终端自己运行 AI 给你的 set-key 命令并粘贴，Key 不经过 AI；也可以发给 AI 代存。" },
  { title: "部分客户端操作一下", time: "1 分钟", text: "豆包工作手动填“新建自定义连接器”表单，WorkBuddy 完全重启（如提示则点“信任”），Claude 桌面版重启。" },
  { title: "每年续一次", time: "每年", text: "Key 最长 1 年有效，到期后重新生成并保存。" },
]

export type RoadmapStatus = "done" | "planned" | "skipped"

export const ROADMAP: { title: string; text: string; status: RoadmapStatus }[] = [
  { title: "核心指标与逐字段来源标注", text: "官方 API 直连、.fit 逐秒复盘、训练负荷、跑力与成绩预测、准备度、恢复时间。", status: "done" },
  { title: "阈值心率 / 阈值配速自动识别", text: "从 .fit 找持续 20–60 分钟的稳定高强度段，不用专门测试。", status: "planned" },
  { title: "跑力自动校准", text: "从 .fit 找最佳 10–30 分钟强度段自动校准，减少手动调参。", status: "planned" },
  { title: "马拉松能力评级", text: "高驰有、佳明没有：基于跑力、近期长距离与周跑量。", status: "planned" },
  { title: "负荷焦点", text: "佳明手表有、API 没开放：按 TE 与心率区间推算低有氧 / 高有氧 / 无氧。", status: "planned" },
  { title: "开放个人调参", text: "最大 / 静息心率、时间常数、准备度阈值等可自行调整，改过的参数写进返回结果。", status: "planned" },
  { title: "耐力分数 / 爬坡分数", text: "依赖佳明私有模型，公开方法难以对齐，暂不做。", status: "skipped" },
  { title: "把课表写进手表", text: "佳明官方 Personal API 只读，不使用非官方登录方式，暂不做。", status: "skipped" },
]

export const FAQ: { q: string; a: string }[] = [
  {
    q: "这是佳明官方的产品吗？",
    a: "不是。本项目与佳明公司无关联，只调用佳明公开的 Personal API，以开源方式发布（MIT）。",
  },
  {
    q: "我的 API Key 安全吗？",
    a: "Key 只保存在你自己电脑上（~/.config/garmin/，仅本人可读），不会上传到任何服务器。推荐自己在终端粘贴保存，这样 Key 也不经过 AI。本工具只读，不能修改你的佳明账号；不用了在佳明网页删掉 Key 立即失效。",
  },
  {
    q: "为什么推算的跑力和手表上的 VO2max 不一样？",
    a: "佳明的 VO2max 算法不公开；我们的跑力用公开的 Daniels–Gilbert 方程，按配速和心率推算。两者口径不同，数值不可直接比较。工具会把两个数并排给出，并分别标注“佳明原样”和“推算”。",
  },
  {
    q: "能把 AI 排好的课表写进手表吗？",
    a: "暂时不能。佳明官方 Personal API 是只读的，我们不使用非官方的账号密码登录方式。",
  },
  {
    q: "国际区账号能用吗？",
    a: "能。安装时选国际区（GARMIN_REGION=com），Key 在 connect.garmin.com 生成即可。",
  },
]
