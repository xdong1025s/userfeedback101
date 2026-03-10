from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from ..config import Config
from ..models import AnalysisResult, FeedbackItem


class DailyReportService:
    def __init__(self, config: Config, output_dir: str = "outputs") -> None:
        self.config = config
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def generate_deep_report(
        self,
        report_date: str,
        day_items: list[tuple[FeedbackItem, AnalysisResult]],
        baseline_items: list[tuple[FeedbackItem, AnalysisResult]],
        cluster_rows: list[dict],
    ) -> tuple[str, str, str]:
        grouped: dict[str, list[tuple[FeedbackItem, AnalysisResult]]] = defaultdict(list)
        sentiment_stats = Counter()
        severity_stats = Counter()

        for feedback, analysis in day_items:
            grouped[analysis.module].append((feedback, analysis))
            sentiment_stats[analysis.sentiment.value] += 1
            severity_stats[analysis.severity.value] += 1

        total = len(day_items)
        baseline_total = len(baseline_items)
        baseline_daily_avg = baseline_total / 7 if baseline_total else 0.0
        trend_delta = total - baseline_daily_avg
        trend_sign = "+" if trend_delta >= 0 else ""

        top_modules = sorted(grouped.items(), key=lambda x: len(x[1]), reverse=True)[:5]
        p0_items = [(f, a) for f, a in day_items if a.is_p0]

        lines: list[str] = []
        lines.append(f"# 用户反馈深度日报 - {report_date}")
        lines.append("")

        lines.append("## 执行摘要")
        lines.append(f"- 昨日反馈总量: {total}")
        lines.append(f"- D-7 日均: {baseline_daily_avg:.1f}")
        lines.append(f"- 趋势变化: {trend_sign}{trend_delta:.1f}")
        lines.append(
            "- 情绪分布: "
            f"正向 {sentiment_stats['positive']} / 中性 {sentiment_stats['neutral']} / 负向 {sentiment_stats['negative']}"
        )
        lines.append(
            "- 严重度分布: "
            f"P0候选 {len(p0_items)} / High {severity_stats['high']} / Medium {severity_stats['medium']} / Low {severity_stats['low']}"
        )
        lines.append("")

        lines.append("## 趋势对比（D-1 vs D-7均值）")
        lines.append(f"- 反馈量变化: {trend_sign}{trend_delta:.1f}")
        if total > baseline_daily_avg * 1.2:
            lines.append("- 结论: 反馈量显著上升，建议重点关注高频模块和P0事件。")
        elif total < baseline_daily_avg * 0.8:
            lines.append("- 结论: 反馈量下降，建议验证是否存在采集波动。")
        else:
            lines.append("- 结论: 反馈量基本持平。")
        lines.append("")

        lines.append("## Top模块")
        if not top_modules:
            lines.append("- 无数据")
        for module, values in top_modules:
            owner = self.config.owner_for_module(module)
            owner_id = self.config.owner_open_id_for_module(module)
            lines.append(f"- {module}: {len(values)} 条 {owner} <at id=\"{owner_id}\"></at>")
        lines.append("")

        lines.append("## 聚类总结")
        if not cluster_rows:
            lines.append("- 当前无聚类结果。")
        for row in cluster_rows[:8]:
            lines.append(
                f"- [{row['module']}] {row['summary']} (count={row['item_count']}, cluster={row['cluster_id']})"
            )
        lines.append("")

        lines.append("## 痛点提炼")
        negatives = [(f, a) for f, a in day_items if a.sentiment.value == "negative"]
        if not negatives:
            lines.append("- 暂未发现明显负向集中痛点。")
        else:
            pain_by_module = Counter(a.module for _, a in negatives)
            for module, cnt in pain_by_module.most_common(5):
                owner = self.config.owner_for_module(module)
                owner_id = self.config.owner_open_id_for_module(module)
                lines.append(f"- {module}: 负向反馈 {cnt} 条，建议 {owner} <at id=\"{owner_id}\"></at> 跟进。")
        lines.append("")

        lines.append("## P0事件")
        if not p0_items:
            lines.append("- 昨日无 P0 事件。")
        for feedback, analysis in p0_items[:10]:
            lines.append(f"- [{analysis.module}] {analysis.summary}")
            if feedback.source_link:
                lines.append(f"  来源: {feedback.source_link}")
        lines.append("")

        lines.append("## 精选原声")
        selected = day_items[:8]
        if not selected:
            lines.append("- 无可选原声。")
        for feedback, analysis in selected:
            lines.append(
                f"- [{analysis.severity.value}/{analysis.sentiment.value}] "
                f"{(feedback.cleaned_content or feedback.content)[:180]}"
            )
            if feedback.source_link:
                lines.append(f"  来源: {feedback.source_link}")
        lines.append("")

        lines.append("## 待决策项")
        lines.append("- 是否对 Top1 模块发起专项修复/优化行动？")
        lines.append("- 是否将 P0 事件加入当周质量周报并追踪复盘？")

        markdown = "\n".join(lines)
        filename = self.output_dir / f"daily_report_{report_date.replace('-', '')}.md"
        filename.write_text(markdown, encoding="utf-8")

        summary = (
            f"昨日 {total} 条反馈，P0候选 {len(p0_items)}，"
            f"Top模块: {', '.join(m for m, _ in top_modules[:3]) if top_modules else '无'}"
        )
        return str(filename), markdown, summary

    def date_range_for_baseline(self, report_date: str) -> tuple[str, str]:
        end = datetime.fromisoformat(report_date).date()
        start = end - timedelta(days=7)
        return start.isoformat(), (end - timedelta(days=1)).isoformat()

    def today_str(self) -> str:
        return date.today().isoformat()
