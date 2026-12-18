"""Plot contracts and trusted code generation, outside the ReAct kernel."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PlotArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: str
    kind: Literal["bar", "line", "scatter", "heatmap", "donut"] = "bar"
    x: str
    y: str
    title: str = Field(default="", max_length=120)
    theme: str | None = Field(
        default=None,
        max_length=40,
        description="浅色主题可选 aurora 极光、midnight 月白或 sunset 落日。省略时使用目录 default_theme。",
    )
    subtitle: str = Field(default="", max_length=300)
    x_label: str = Field(default="", max_length=100)
    y_label: str = Field(default="", max_length=100)
    unit: str = Field(default="", max_length=20)
    group: str | None = Field(default=None, description="折线/散点分系列的列名")
    label: str | None = Field(default=None, description="散点中对象名称的列名")
    hero_field: str | None = Field(
        default=None,
        description="英雄正式名所在的分类、系列或标注列。hero_name、英雄等常用列会自动识别，其他列名可显式指定。",
    )
    value: str | None = Field(default=None, description="热力图长表的数值列；散点气泡面积的数值列")
    aggregation: Literal["sum", "mean", "max", "min"] | None = None
    fill_value: float | None = Field(default=None, allow_inf_nan=False)
    annotate: bool = True
    caption: str = Field(default="", max_length=300)


def hero_columns(args):
    """Limit portraits to visible category fields, never nicknames or metrics."""
    fields = {
        "bar": [args.x],
        "donut": [args.x],
        "line": [args.x, args.group],
        "scatter": [args.group, args.label if args.annotate else None],
        "heatmap": [args.x, args.y if args.value else None],
    }[args.kind]
    if args.hero_field:
        if args.hero_field not in fields:
            raise ValueError("hero_field 必须是图中展示的分类、分组或标签列")
        return [args.hero_field]
    headings = {args.x: args.x_label, args.y: args.y_label}
    names = {"hero", "heroname", "playerheroname", "英雄", "英雄名", "英雄名称"}
    return [
        field
        for field in dict.fromkeys(fields)
        if field and (field.lower().replace("_", "") in names or headings.get(field) in names)
    ]


def build_plot_code(args, dataset, catalog):
    theme = args.theme or (catalog or {}).get("default_theme")
    if not catalog or theme not in catalog["themes"]:
        raise ValueError("未知绘图主题，请先读取list_plot_templates")
    if not dataset.get("rows"):
        raise ValueError("数据集没有可绘制的数据")
    fields = {args.x, args.y, *[v for v in (args.group, args.label, args.value) if v]}
    missing = fields - set(dataset["columns"])
    if missing:
        raise ValueError("绘图字段不存在：" + ", ".join(sorted(missing)))
    params = args.model_dump(exclude={"dataset_id", "theme", "hero_field"})
    if dataset.get("truncated"):
        params["caption"] = ("查询结果已截断，图表仅展示返回数据 · " + params["caption"]).strip(" ·")
    return f"result = render_chart(df, {params!r}, plot_themes[{theme!r}])"
