"""Trusted HOK bindings; adding a function does not add a model tool schema."""

from typing import Literal

from pydantic import Field, create_model

from glorybond.agent.function_calls import FunctionArgs, FunctionCatalog, FunctionOutput


def _text(value):
    return FunctionOutput(text=str(value) if value is not None else "当前没有可用结果")


def _text_image(value):
    return FunctionOutput(text=value[0] or "", images=[value[1]] if value[1] else [])


def _image_text(value):
    return FunctionOutput(text=value[1] or "", images=[value[0]] if value[0] else [])


def build_hok_function_catalog(functions, *, player_keys, player_aliases=None, online_keys=None, steam_player_keys=(), policy=None):
    """functions is a trusted application namespace, never a model argument."""
    from glorybond.config.players import ai_request
    policy = dict(policy or {})
    player_aliases = player_aliases or {}
    catalog = FunctionCatalog(**{key: policy[key] for key in
        ("max_calls", "timeout_seconds", "max_result_chars") if key in policy})
    online_keys = player_keys if online_keys is None else online_keys

    def key_field(keys):
        return (Literal[tuple(sorted(set(keys)))] if keys else str,
                Field(description="权威参考目录中的 player_key，不接受昵称、QQ或猜测的玩家键"))

    player_field = key_field(player_keys)
    days = (int, Field(default=30, ge=1, le=366, strict=True))
    top = (int, Field(default=5, ge=1, le=20, strict=True))
    minimum = (int, Field(default=2, ge=1, le=1000, strict=True))
    season = (bool, Field(default=False, strict=True))

    def add(name, description, category, fields=None, *, project=_text, bind=None):
        model = create_model("HOK_" + name, __base__=FunctionArgs, **(fields or {}))
        # Resolve exactly once from an application-owned name. There is no
        # getattr/import/eval based on model input, nor automatic module scan.
        function = functions[name]

        def handler(args, ctx):
            values = args.model_dump()
            token = ai_request.set(True)
            try:
                allowed = {"steam_playtime_process": steam_player_keys,
                           "player_status_process": online_keys}.get(name, player_keys)
                for field in ("player", "username", "realname"):
                    if field in values and values[field] not in allowed:
                        raise ValueError("该玩家未开放 AI 查询")
                if bind:
                    values = bind(values, ctx)
                return project(function(**values))
            finally:
                ai_request.reset(token)

        catalog.register(name=name, description=description, category=category,
                         args_model=model, handler=handler)

    def owner(values, ctx):
        player = ctx.principal.attributes.get("identity", {}).get("player_key")
        if player not in player_keys:
            raise ValueError("当前用户没有唯一绑定的玩家，不能查询本人今日英雄")
        return {"realname": player, "ignore_limit": False, "ai_comment": False}

    def report(values, ctx):
        # Keep natural-language dispatch and AI commentary out of this adapter.
        player = values["player"]
        aliases = [player, *player_aliases.get(player, [])]
        label = next((name for name in aliases if functions["extract_name"](name) == player), None)
        if label is None:
            raise ValueError("该玩家没有可唯一识别的战报名称")
        return {"rcv_msg": f"{label}战报${values['days_ago'] or ''}"}

    def representative(value):
        return FunctionOutput(text="\n".join(filter(None, [value.get("text"), value.get("commentary")]))
            if value.get("found") else "该日期没有代表局", images=[value["image_path"]] if value.get("image_path") else [])

    add("online_process", "查询登记玩家的王者与 Steam 在线状态。Steam 按游戏提供的资料显示模式、进度和组内人数。"
        "同组可能指同一服务器，不能据此判断组队关系。缺少人数时不能推断单人游玩。", "players",
        project=lambda value: FunctionOutput(text=(value[0] + ("\n部分数据源查询失败" if value[1] else ""))
            if isinstance(value, tuple) else str(value)))
    add("player_status_process", "查询指定登记玩家的王者当前在线/游戏状态和上次离线时间（上次下线，营地资料）；"
        "不提供上次登录时间，不能据此断言多久没上线；缺失字段保持未知", "players",
        {"realname": key_field(online_keys)}, project=lambda value: FunctionOutput(text=value["text"], data=value["data"]))
    add("peak_rank_process", "查询本地历史巅峰排名，返回各玩家最近记录", "rankings")
    add("single_process", "查询指定玩家当天或前若干天的单日战报，不生成额外AI点评", "players",
        {"player": player_field, "days_ago": (int, Field(default=0, ge=0, le=366, strict=True))},
        bind=report, project=lambda value: _text(value[0] if value else None))
    add("heropower_process", "查询玩家英雄荣耀战力与地区排名", "heroes", {"realname": player_field})
    add("allhero_process", "查询玩家常用英雄、场次、胜率与战力", "heroes", {"realname": player_field})
    add("single_player_mult_hero_process", "统计单个玩家近期或本赛季的英雄表现榜单", "heroes",
        {"username": player_field, "days": days, "top_n": top, "min_games": minimum, "this_season": season})
    add("mult_player_mult_hero_process", "统计全部配置玩家近期或本赛季的英雄表现榜单", "heroes",
        {"days": days, "top_n": top, "min_games": minimum, "this_season": season})
    add("honor_power_query_process", "查询指定英雄与地区的荣耀战力门槛；英雄名和地区放query_text", "heroes",
        {"realname": player_field, "query_text": (str, Field(min_length=2, max_length=100))})
    add("todayhero_process", "查询调用者本人的今日英雄推荐，沿用当天缓存与次数限制", "heroes",
        bind=owner, project=lambda value: FunctionOutput(text="\n".join(filter(None, value[:2])),
            images=[value[2]] if value[2] else []))
    add("hero_tier_query_process", "获取当前英雄梯度长图", "heroes", project=lambda value:
        FunctionOutput(images=[value]) if value else _text(None))
    add("gradeanalyze_process", "生成玩家评分和星数趋势图与分析", "visuals", {"realname": player_field}, project=_image_text)
    add("watchbattle_process", "获取玩家当前对局观战截图与说明", "visuals", {"realname": player_field}, project=_image_text)
    add("recentgames_process", "查询玩家最近两周的王者和Steam游戏时长", "activity", {"realname": player_field})
    steam_player_type = Literal[tuple(sorted(set(steam_player_keys)))] if steam_player_keys else str
    add("steam_playtime_process", "查询Steam每日快照差分统计：指定日期范围start_date到end_date（北京时间，含首尾）各游戏时长。"
        "日期表示当日王者导出批次至次日同批次的采样区间，非零点自然日；结果含day_boundary_time及实际采样时间。"
        "最多366天，不能查今天或未来；仅有开始采集后的记录，缺基线或漏采不算零。"
        "分页遍历所有游戏；指定appid可看逐日明细及缺失原因", "activity",
        {"realname": (steam_player_type, Field(description="已登记Steam账号的player_key，可通过参考目录查询")),
         "start_date": (str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")),
         "end_date": (str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")),
         "appid": (int | None, Field(default=None, gt=0, strict=True)),
         "offset": (int, Field(default=0, ge=0, strict=True)),
         "limit": (int, Field(default=20, ge=1, le=20, strict=True))},
        project=lambda value: FunctionOutput(data=value))
    add("gametime_rank_process", "生成游戏时长排行图片；Steam来源固定近两周，王者使用days", "activity",
        {"days": (int, Field(default=14, ge=1, le=366, strict=True))}, project=_text_image)
    add("representative_battle_query_impl", "查询指定日期的代表局文字、图片及点评；支持今天、昨天或具体日期", "battles",
        {"query_text": (str, Field(default="今天", max_length=100))}, project=representative)
    return catalog
