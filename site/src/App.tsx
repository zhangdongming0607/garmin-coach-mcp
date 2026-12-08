import { useEffect, useState, type ReactNode } from "react"
import {
  Activity,
  ArrowRight,
  ChevronRight,
  CircleSlash,
  CalendarClock,
  Check,
  CircleCheck,
  Copy,
  Eye,
  KeyRound,
  Moon,
  MousePointerClick,
  Save,
  Scale,
  SlidersHorizontal,
  Star,
  Sun,
} from "lucide-react"

import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { cn } from "@/lib/utils"
import {
  ALGORITHMS,
  CLIENT_STATUS,
  CLIENTS,
  CLIENTS_TESTED_ON,
  DEMO_ROWS,
  DOCS,
  FAQ,
  HUMAN_STEPS,
  PIPELINE,
  PIPELINE_NOTES,
  REPO,
  ROADMAP,
  STARGAZERS,
  TIERS,
  type ClientStatus,
  type RoadmapStatus,
  type Tier,
} from "@/content"
import INSTALL_PROMPT from "@/install-prompt.txt?raw"

const NAV = [
  { href: "#vision", label: "愿景" },
  { href: "#install", label: "安装" },
  { href: "#sources", label: "数据来源" },
  { href: "#roadmap", label: "路线图" },
  { href: "#clients", label: "客户端" },
  { href: "#faq", label: "常见问题" },
]

const MANUAL_STEPS = `git clone https://github.com/zhangdongming0607/garmin-coach-mcp.git
cd garmin-coach-mcp
uv run garmin-coach set-key      # 粘贴佳明 Personal API Key
uv run garmin-coach status       # 看到 "token_valid": true
uv run garmin-coach mcp-config   # 输出本机绝对路径的客户端配置`

const SOURCES_SAMPLE = `// get_running_fitness 返回（节选）
"data_sources": {
  "rule": "…derived 向用户引用时必须注明“推算”…",
  "garmin": [
    "garmin_vo2max",
    "heart_rate.lactate_threshold_hr_bpm"
  ],
  "computed": ["garmin_vo2max.change_90d"],
  "derived": ["running_fitness"]
}`

function GitHubIcon({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true" className={className} fill="currentColor">
      <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z" />
    </svg>
  )
}

function TierBadge({ tier, technical = false }: { tier: Tier; technical?: boolean }) {
  const t = TIERS[tier]
  return (
    <Badge variant="outline" className="gap-1.5 font-normal">
      <span className={cn("size-1.5 rounded-full", t.dot)} />
      {technical ? <span className="font-mono">{t.label}</span> : t.title}
    </Badge>
  )
}

function StatusBadge({ status }: { status: ClientStatus }) {
  const dot = { tested: "bg-emerald-500", pending: "bg-amber-500", blocked: "bg-muted-foreground/50", untested: "bg-muted-foreground/30" }[status]
  return (
    <Badge variant={status === "tested" ? "outline" : "secondary"} className="gap-1.5 font-normal">
      <span className={cn("size-1.5 rounded-full", dot)} />
      {CLIENT_STATUS[status]}
    </Badge>
  )
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
    } catch {
      const ta = Object.assign(document.createElement("textarea"), { value: text })
      document.body.appendChild(ta)
      ta.select()
      document.execCommand("copy")
      ta.remove()
    }
    setCopied(true)
    setTimeout(() => setCopied(false), 1600)
  }
  return (
    <Button variant="outline" size="sm" onClick={copy}>
      {copied ? <Check data-icon="inline-start" /> : <Copy data-icon="inline-start" />}
      {copied ? "已复制" : "复制"}
    </Button>
  )
}

function useStars() {
  const [stars, setStars] = useState<number | null>(null)
  useEffect(() => {
    fetch("https://api.github.com/repos/zhangdongming0607/garmin-coach-mcp")
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => typeof d?.stargazers_count === "number" && setStars(d.stargazers_count))
      .catch(() => {})
  }, [])
  return stars
}

function StarButton({ size = "sm", label = "Star" }: { size?: "sm" | "lg"; label?: string }) {
  const stars = useStars()
  return (
    <Button variant="outline" size={size} className={size === "lg" ? "px-4" : undefined} asChild>
      <a href={REPO}>
        <GitHubIcon className="size-4" />
        <Star data-icon="inline-start" className="fill-amber-400 text-amber-400" />
        {label}
        {!!stars && <span className="ml-1 border-l pl-2 tabular-nums text-muted-foreground">{stars}</span>}
      </a>
    </Button>
  )
}

function ThemeToggle() {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"))
  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark)
    localStorage.setItem("theme", dark ? "dark" : "light")
  }, [dark])
  return (
    <Button variant="ghost" size="icon-sm" aria-label="切换深浅色" onClick={() => setDark((d) => !d)}>
      {dark ? <Sun /> : <Moon />}
    </Button>
  )
}

function Section({ id, eyebrow, title, description, children }: { id: string; eyebrow: string; title: string; description?: ReactNode; children: ReactNode }) {
  return (
    <section id={id} className="border-t py-20 md:py-24">
      <div className="mx-auto max-w-6xl px-6">
        <div className="max-w-2xl">
          <p className="text-sm font-medium text-muted-foreground">{eyebrow}</p>
          <h2 className="mt-2 text-3xl font-semibold tracking-tight text-balance md:text-4xl">{title}</h2>
          {description && <p className="mt-4 text-base leading-7 text-muted-foreground text-pretty">{description}</p>}
        </div>
        <div className="mt-12">{children}</div>
      </div>
    </section>
  )
}

function CodeBlock({ children }: { children: string }) {
  return (
    <pre className="overflow-x-auto rounded-lg bg-muted p-4 font-mono text-[13px] leading-6 text-foreground/90">
      <code>{children}</code>
    </pre>
  )
}

function Header() {
  return (
    <header className="sticky top-0 z-50 border-b bg-background/80 backdrop-blur supports-[backdrop-filter]:bg-background/60">
      <div className="mx-auto flex h-14 max-w-6xl items-center gap-6 px-6">
        <a href="#top" className="flex items-center gap-2 font-semibold tracking-tight">
          <span className="flex size-7 items-center justify-center rounded-md bg-primary text-primary-foreground">
            <Activity className="size-4" />
          </span>
          garmin-coach-mcp
        </a>
        <nav className="hidden items-center gap-1 md:flex">
          {NAV.map((n) => (
            <Button key={n.href} variant="ghost" size="sm" className="text-muted-foreground" asChild>
              <a href={n.href}>{n.label}</a>
            </Button>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-1">
          <StarButton />
          <ThemeToggle />
        </div>
      </div>
    </header>
  )
}

function Hero() {
  return (
    <section id="top" className="relative overflow-hidden">
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 opacity-50 bg-[linear-gradient(to_right,var(--border)_1px,transparent_1px),linear-gradient(to_bottom,var(--border)_1px,transparent_1px)] bg-[size:56px_56px] [mask-image:radial-gradient(ellipse_60%_50%_at_50%_0%,black_30%,transparent_100%)]"
      />
      <div className="relative mx-auto flex max-w-6xl flex-col items-center px-6 pt-20 pb-16 text-center md:pt-28">
        <a href="#sources">
          <Badge variant="secondary" className="h-7 gap-2 rounded-full px-3 text-[13px] font-normal">
            <span className="size-1.5 rounded-full bg-emerald-500" />
            每个字段都标注数据来源
            <ArrowRight className="size-3.5!" />
          </Badge>
        </a>
        <h1 className="mt-6 max-w-4xl text-4xl font-semibold tracking-tight text-balance sm:text-5xl md:text-6xl md:leading-[1.08]">
          <span className="inline-block">让 AI 读懂你的佳明跑步数据，</span>
          <span className="inline-block">每个数都说得清来源</span>
        </h1>
        <p className="mt-6 max-w-2xl text-lg leading-8 text-muted-foreground text-pretty">
          基于佳明官方 Personal API 的开源跑步教练 MCP，支持中国区与国际区。补齐佳明 API 没开放的训练负荷、跑力、准备度和恢复时间，公式、参数、文献全部公开。
        </p>
        <div className="mt-8 flex flex-wrap justify-center gap-3">
          <Button size="lg" className="px-4" asChild>
            <a href="#install">
              交给 AI 安装
              <ArrowRight data-icon="inline-end" />
            </a>
          </Button>
          <Button size="lg" variant="outline" className="px-4" asChild>
            <a href={DOCS.metrics}>查看算法与参数</a>
          </Button>
        </div>
        <a href={REPO} className="mt-5 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
          <Star className="size-4 fill-amber-400 text-amber-400" />
          觉得有用？在 GitHub 上点个 Star，让更多跑者看到
        </a>

        <div className="mt-14 w-full max-w-3xl rounded-xl border bg-card p-1.5 text-left shadow-[0_24px_60px_-24px_rgba(0,0,0,0.25)]">
          <div className="flex items-center gap-1.5 px-3 py-2">
            <span className="size-2.5 rounded-full bg-muted-foreground/25" />
            <span className="size-2.5 rounded-full bg-muted-foreground/25" />
            <span className="size-2.5 rounded-full bg-muted-foreground/25" />
            <span className="ml-3 text-xs text-muted-foreground">你的 AI 助手 · 已接入 garmin-coach</span>
          </div>
          <div className="space-y-4 rounded-lg border bg-background p-5">
            <div className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-sm bg-primary px-4 py-2.5 text-sm text-primary-foreground">
              我最近 7 天跑了多少？跑力和佳明 VO2max 分别多少？每个数注明来源。
            </div>
            <div className="max-w-[92%] rounded-2xl rounded-bl-sm border bg-muted/40 px-4 py-2 text-sm">
              {DEMO_ROWS.map((r) => (
                <div key={r.label} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-dashed py-2.5 last:border-b-0">
                  <span className="text-muted-foreground">{r.label}</span>
                  <span className="flex items-center gap-2.5 font-medium tabular-nums">
                    {r.value}
                    <TierBadge tier={r.tier} />
                  </span>
                </div>
              ))}
              <p className="pt-1 pb-2 text-xs leading-5 text-muted-foreground">
                跑力由 Daniels–Gilbert 方程按你的配速与心率推算，和手表 VO2max 口径不同，数值不可直接比较。
              </p>
            </div>
          </div>
        </div>

        <div className="mt-14 grid w-full max-w-3xl grid-cols-2 divide-y rounded-xl border sm:grid-cols-4 sm:divide-x sm:divide-y-0">
          {[
            ["8", "个 MCP 工具"],
            ["3", "级数据来源标注"],
            ["200+", "项单元测试"],
            ["0", "个数由大模型计算"],
          ].map(([n, l]) => (
            <div key={l} className="px-4 py-5">
              <div className="text-2xl font-semibold tracking-tight tabular-nums">{n}</div>
              <div className="mt-1 text-xs text-muted-foreground">{l}</div>
            </div>
          ))}
        </div>
      </div>
    </section>
  )
}

function Vision() {
  const items = [
    { icon: Scale, title: "把数据对齐", text: "佳明 API 不给、但跑者需要的指标，用公开的运动科学方法补齐，并尽量和手表对齐；高驰等平台有而佳明没有的有用指标，也会逐步补上。" },
    { icon: Eye, title: "开源透明", text: "每个数都标明是佳明原样给的还是我们算的。算的部分，公式、参数默认值、参考文献全部公开，文档和代码由测试自动比对。" },
    { icon: SlidersHorizontal, title: "一起校准", text: "推算值和手表、比赛成绩差得多？把两边的数告诉我们。反馈越多，默认参数调得越准，每次调整的记录同样公开。" },
  ]
  return (
    <Section id="vision" eyebrow="愿景" title="开源、透明、可校准的跑步数据" description="佳明手表上的高阶指标用的是不公开的算法，官方 API 也不开放这些数。我们想把它补上，并且做成完全透明的。">
      <div className="grid gap-4 md:grid-cols-3">
        {items.map(({ icon: Icon, title, text }) => (
          <Card key={title}>
            <CardHeader>
              <div className="mb-2 flex size-9 items-center justify-center rounded-lg border bg-muted/50">
                <Icon className="size-4" />
              </div>
              <CardTitle>{title}</CardTitle>
              <CardDescription className="leading-6">{text}</CardDescription>
            </CardHeader>
          </Card>
        ))}
      </div>
    </Section>
  )
}

function Install() {
  const icons = [KeyRound, Save, MousePointerClick, CalendarClock]
  return (
    <Section
      id="install"
      eyebrow="安装"
      title="安装这件事，交给你的 AI 助手"
      description="把下面这段话发给任何能执行终端命令的 AI 助手（WorkBuddy、豆包工作“本地电脑”模式、Hermes、Codex、Cursor、Claude Code 等），它会读安装说明，下载、配置并接入它自己。"
    >
      <Tabs defaultValue="agent" className="gap-4">
        <TabsList>
          <TabsTrigger value="agent">交给 AI（推荐）</TabsTrigger>
          <TabsTrigger value="manual">自己动手</TabsTrigger>
        </TabsList>
        <TabsContent value="agent">
          <Card>
            <CardHeader>
              <CardTitle>发给你的 AI 助手</CardTitle>
              <CardDescription>遇到需要你亲自操作的步骤，它会停下来告诉你怎么做。</CardDescription>
              <CardAction>
                <CopyButton text={INSTALL_PROMPT.trim()} />
              </CardAction>
            </CardHeader>
            <CardContent>
              <pre className="rounded-lg bg-muted p-4 font-mono text-[13px] leading-7 whitespace-pre-wrap [overflow-wrap:anywhere]">{INSTALL_PROMPT.trim()}</pre>
            </CardContent>
          </Card>
        </TabsContent>
        <TabsContent value="manual">
          <Card>
            <CardHeader>
              <CardTitle>需要 git 和 uv</CardTitle>
              <CardDescription>
                各客户端（Hermes、Codex、Claude Code、Cursor、豆包工作、WorkBuddy……）的具体接入方式见{" "}
                <a className="font-medium text-foreground underline underline-offset-4" href={DOCS.install}>
                  详细安装步骤
                </a>
                。
              </CardDescription>
              <CardAction>
                <CopyButton text={MANUAL_STEPS} />
              </CardAction>
            </CardHeader>
            <CardContent>
              <CodeBlock>{MANUAL_STEPS}</CodeBlock>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>

      <h3 className="mt-16 text-lg font-semibold tracking-tight">需要你亲自做的事</h3>
      <p className="mt-1 text-sm text-muted-foreground">AI 能做大部分步骤，下面这几件只能你自己来。</p>
      <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {HUMAN_STEPS.map((s, i) => {
          const Icon = icons[i]
          return (
            <Card key={s.title} size="sm">
              <CardHeader>
                <div className="mb-1 flex items-center justify-between">
                  <Icon className="size-4 text-muted-foreground" />
                  <Badge variant="secondary" className="font-normal">{s.time}</Badge>
                </div>
                <CardTitle>{s.title}</CardTitle>
                <CardDescription className="leading-6">{s.text}</CardDescription>
              </CardHeader>
            </Card>
          )
        })}
      </div>
      <p className="mt-4 text-sm text-muted-foreground">
        生成 Key：
        <a className="font-medium text-foreground underline underline-offset-4" href="https://connect.garmin.cn/app/settings/personalApiToken">中国区</a>
        {" / "}
        <a className="font-medium text-foreground underline underline-offset-4" href="https://connect.garmin.com/app/settings/personalApiToken">国际区</a>
        。Key 只保存在你自己电脑上，本工具只读，不能修改你的佳明账号。
      </p>
    </Section>
  )
}

function Sources() {
  return (
    <Section
      id="sources"
      eyebrow="数据来源"
      title="数据是怎么来的"
      description={
        <>
          从手表到 AI 的每一步都公开。每个工具的返回都带 <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-sm text-foreground">data_sources</code>，逐字段标明来源，并要求 AI 引用推算值时必须注明“推算”，不能说成手表数据。
        </>
      }
    >
      <h3 className="text-lg font-semibold tracking-tight">数据链路</h3>
      <ol className="mt-6 grid gap-3 md:grid-cols-5">
        {PIPELINE.map((step, i) => (
          <li key={step.title} className="relative">
            <Card size="sm" className={cn("h-full", i === 3 && "ring-2 ring-foreground/80")}>
              <CardHeader>
                <div className="font-mono text-xs text-muted-foreground">0{i + 1}</div>
                <CardTitle>{step.title}</CardTitle>
                <CardDescription className="leading-5">{step.text}</CardDescription>
              </CardHeader>
            </Card>
            {i < PIPELINE.length - 1 && (
              <ChevronRight className="absolute top-1/2 -right-3 z-10 hidden size-4 -translate-y-1/2 rounded-full bg-background text-muted-foreground md:block" />
            )}
          </li>
        ))}
      </ol>
      <ul className="mt-4 space-y-1 text-sm text-muted-foreground">
        {PIPELINE_NOTES.map((n) => (
          <li key={n} className="flex gap-2">
            <Check className="mt-0.5 size-4 shrink-0 text-emerald-500" />
            {n}
          </li>
        ))}
      </ul>

      <h3 className="mt-16 text-lg font-semibold tracking-tight">现在有哪些数据</h3>
      <p className="mt-1 text-sm text-muted-foreground">按来源分三类。完整字段清单见指标说明。</p>
      <div className="mt-6 grid gap-4 md:grid-cols-3">
        {(Object.keys(TIERS) as Tier[]).map((k) => {
          const t = TIERS[k]
          return (
            <Card key={k}>
              <CardHeader>
                <div className="mb-1">
                  <TierBadge tier={k} technical />
                </div>
                <CardTitle>{t.title}</CardTitle>
                <CardDescription className="leading-6">{t.text}</CardDescription>
              </CardHeader>
              <CardContent className="flex flex-row flex-wrap gap-1.5">
                {t.examples.map((e) => (
                  <Badge key={e} variant="secondary" className="font-normal">{e}</Badge>
                ))}
              </CardContent>
            </Card>
          )
        })}
      </div>

      <Tabs defaultValue="algorithms" className="mt-12 gap-4">
        <TabsList>
          <TabsTrigger value="algorithms">主要算法</TabsTrigger>
          <TabsTrigger value="payload">AI 收到的数据</TabsTrigger>
        </TabsList>
        <TabsContent value="algorithms">
          <div className="overflow-hidden rounded-xl border">
            <Table>
              <TableHeader>
                <TableRow className="bg-muted/50 hover:bg-muted/50">
                  <TableHead className="pl-4">指标</TableHead>
                  <TableHead>标注</TableHead>
                  <TableHead>怎么算</TableHead>
                  <TableHead className="hidden pr-4 md:table-cell">依据</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {ALGORITHMS.map((a) => (
                  <TableRow key={a.name}>
                    <TableCell className="pl-4 font-medium whitespace-nowrap">{a.name}</TableCell>
                    <TableCell><TierBadge tier={a.tier} /></TableCell>
                    <TableCell className="min-w-56 whitespace-normal text-muted-foreground">{a.how}</TableCell>
                    <TableCell className="hidden pr-4 text-muted-foreground md:table-cell">{a.basis}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
          <p className="mt-4 text-sm text-muted-foreground">
            完整公式、全部参数默认值、参考文献与和手表的已知差异见{" "}
            <a className="font-medium text-foreground underline underline-offset-4" href={DOCS.metrics}>指标说明</a>
            。所有计算由 Python 纯函数完成并有单元测试，大模型一个数都不算。
          </p>
        </TabsContent>
        <TabsContent value="payload">
          <Card>
            <CardHeader>
              <CardTitle>以“跑力”工具为例</CardTitle>
              <CardDescription>
                返回末尾附一份来源清单，路径越具体越优先，<code className="font-mono">a[]</code> 表示列表中每一项。测试保证每个工具返回的每个字段都有标注；推算结果另带 <code className="font-mono">provenance</code>（方法、输入、文档链接）。
              </CardDescription>
            </CardHeader>
            <CardContent>
              <CodeBlock>{SOURCES_SAMPLE}</CodeBlock>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </Section>
  )
}

function Clients() {
  return (
    <Section id="clients" eyebrow="客户端" title="支持的 AI 客户端" description={`任何支持本地（stdio）MCP 的客户端都能用。下面是实测情况（${CLIENTS_TESTED_ON}）。`}>
      <div className="overflow-hidden rounded-xl border">
        <Table>
          <TableHeader>
            <TableRow className="bg-muted/50 hover:bg-muted/50">
              <TableHead className="pl-4">客户端</TableHead>
              <TableHead>状态</TableHead>
              <TableHead className="pr-4">说明</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {CLIENTS.map((c) => (
              <TableRow key={c.name}>
                <TableCell className="pl-4 font-medium whitespace-nowrap">{c.name}</TableCell>
                <TableCell><StatusBadge status={c.status} /></TableCell>
                <TableCell className="min-w-56 pr-4 whitespace-normal text-muted-foreground">{c.note}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      <p className="mt-4 text-sm text-muted-foreground">
        你跑通了某个客户端？
        <a className="font-medium text-foreground underline underline-offset-4" href={DOCS.clientReport}>告诉我们</a>
        ，我们会更新这张表。
      </p>
    </Section>
  )
}

const ROADMAP_STATUS: Record<RoadmapStatus, string> = { done: "已完成", planned: "计划中", skipped: "暂不做" }

function Roadmap() {
  return (
    <Section
      id="roadmap"
      eyebrow="路线图"
      title="未来扩展计划"
      description="先补佳明 API 没开放的指标，再补其他平台（如高驰）有而佳明没有的指标。新增推算指标沿用同一套规矩：公式、输入、参数表（与代码自动比对）、文献、单元测试缺一不可。"
    >
      <ol className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {ROADMAP.map((r) => (
          <li key={r.title}>
            <Card size="sm" className={cn("h-full", r.status === "skipped" && "bg-muted/40 opacity-80")}>
              <CardHeader>
                <div className="mb-1 flex items-center gap-2 text-xs font-medium text-muted-foreground">
                  {r.status === "done" && <CircleCheck className="size-4 text-emerald-500" />}
                  {r.status === "planned" && <span className="size-4 rounded-full border-2 border-dashed border-muted-foreground/50" />}
                  {r.status === "skipped" && <CircleSlash className="size-4" />}
                  {ROADMAP_STATUS[r.status]}
                </div>
                <CardTitle>{r.title}</CardTitle>
                <CardDescription className="leading-6">{r.text}</CardDescription>
              </CardHeader>
            </Card>
          </li>
        ))}
      </ol>
      <p className="mt-4 text-sm text-muted-foreground">
        想要什么指标？欢迎
        <a className="font-medium text-foreground underline underline-offset-4" href={DOCS.issues}>在 GitHub 提 issue</a>
        。
      </p>
    </Section>
  )
}

function Faq() {
  return (
    <Section id="faq" eyebrow="常见问题" title="常见问题">
      <Accordion type="single" collapsible className="max-w-3xl">
        {FAQ.map((f) => (
          <AccordionItem key={f.q} value={f.q}>
            <AccordionTrigger className="text-base">{f.q}</AccordionTrigger>
            <AccordionContent className="leading-7 text-muted-foreground">{f.a}</AccordionContent>
          </AccordionItem>
        ))}
      </Accordion>
    </Section>
  )
}

function Feedback() {
  const stars = useStars()
  return (
    <section id="feedback" className="border-t py-20 md:py-24">
      <div className="mx-auto grid max-w-6xl gap-4 px-6 lg:grid-cols-5">
        <Card className="lg:col-span-2">
          <CardHeader>
            <div className="mb-2 flex size-9 items-center justify-center rounded-lg border bg-muted/50">
              <Star className="size-4 fill-amber-400 text-amber-400" />
            </div>
            <CardTitle className="text-2xl font-semibold tracking-tight">欢迎来 GitHub 点个 Star</CardTitle>
            <CardDescription className="leading-7">
              这是个人维护的开源项目。一个 Star 能让更多跑者看到它，也是我们继续补指标、做校准的动力。
            </CardDescription>
          </CardHeader>
          <CardContent className="mt-auto flex flex-row flex-wrap items-center gap-3">
            <Button asChild>
              <a href={REPO}>
                <Star data-icon="inline-start" />
                去 GitHub 点 Star
              </a>
            </Button>
            <Button variant="outline" asChild>
              <a href={STARGAZERS}>{stars ? `已有 ${stars} 位跑者 Star` : "看看谁点了 Star"}</a>
            </Button>
          </CardContent>
        </Card>

        <Card className="bg-muted/40 lg:col-span-3">
          <CardContent className="flex flex-col gap-8 py-2 md:flex-row md:items-center md:justify-between">
            <div className="max-w-md">
              <h2 className="text-2xl font-semibold tracking-tight">帮我们把数据校准得更准</h2>
              <p className="mt-3 leading-7 text-muted-foreground">
                推算值和手表显示、实际比赛成绩差得多？提交一条校准反馈，写上两边的数和手表型号即可，不需要上传任何原始文件或 Key。
              </p>
              <div className="mt-6 flex flex-wrap gap-3">
                <Button asChild>
                  <a href={DOCS.calibration}>
                    提交校准反馈
                    <ArrowRight data-icon="inline-end" />
                  </a>
                </Button>
                <Button variant="outline" asChild>
                  <a href={DOCS.issues}>查看所有反馈</a>
                </Button>
              </div>
            </div>
            <div className="w-full shrink-0 divide-y rounded-lg border bg-background text-sm md:w-64">
              {[
                ["本工具 · 跑力", "45.2", "derived"],
                ["手表 · VO2max", "51.7", "garmin"],
                ["10K 实际成绩", "?", null],
              ].map(([k, v, tier]) => (
                <div key={k} className="flex items-center justify-between gap-4 px-4 py-3">
                  <span className="whitespace-nowrap text-muted-foreground">{k}</span>
                  <span className="flex items-center gap-2 font-medium tabular-nums">
                    {v}
                    {tier && <TierBadge tier={tier as Tier} />}
                  </span>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      </div>
    </section>
  )
}

export default function App() {
  return (
    <div className="min-h-svh">
      <Header />
      <main>
        <Hero />
        <Vision />
        <Install />
        <Sources />
        <Roadmap />
        <Clients />
        <Faq />
        <Feedback />
      </main>
      <footer className="border-t">
        <div className="mx-auto flex max-w-6xl flex-col gap-3 px-6 py-8 text-sm text-muted-foreground md:flex-row md:items-center md:justify-between">
          <span>本项目与佳明（Garmin）公司无关联，仅调用佳明公开的 Personal API。MIT License。</span>
          <div className="flex gap-4">
            <a className="hover:text-foreground" href={REPO}>GitHub</a>
            <a className="hover:text-foreground" href={DOCS.install}>安装</a>
            <a className="hover:text-foreground" href={DOCS.metrics}>指标说明</a>
          </div>
        </div>
      </footer>
    </div>
  )
}
