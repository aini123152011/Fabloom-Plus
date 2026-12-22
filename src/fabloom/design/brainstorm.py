"""把产品构想和备选路线转成可复核的供电、空间、预算和采购比较。"""

from decimal import Decimal
from pathlib import Path

from pydantic import Field, model_validator

from ..core import Name, StrictModel, combined_status
from ..core.storage import local_file
from ..engineering.feasibility import Demand, Limits, engineering_margins
from ..models.mechanical import Mechanical
from ..project import get_project_context
from ..project.tasks import State, Task, publish_task, read_tasks
from ..sourcing.budget import Amount, CostPlan
from ..sourcing.catalog import Catalog, refresh_catalogs
from ..sourcing.cost import price_batch
from ..sourcing.providers import Provider
from .modules import Assembly, AssemblyPlan, assemble


class Route(StrictModel):
    """可独立核算的技术路线。

    Attributes:
        solution: 器件组合和方案说明。
        tradeoff: 相对其他路线的代价或优势。
        features: 能满足的必需功能，省略表示覆盖范围待核对。
        demand: 估计的供电和机械需求。
        bom_per_board: 单板装用物料估值，币种沿用成本契约。
        catalog: 候选报价清单相对于产品目录的路径，与手工估值二选一。
        assembly: 相对产品目录的模块组合计划，自动推导需求与采购清单。
        risks: 待验证的方案风险。
    """

    solution: Name
    tradeoff: Name | None = None
    features: list[Name] | None = None
    demand: Demand = Demand()
    bom_per_board: Amount | None = None
    catalog: Name | None = None
    assembly: Name | None = None
    risks: list[Name] = []


class Proposal(StrictModel):
    """一项需求探索的可计算输入。

    Attributes:
        must_have: 必需功能，按名称与各路线对照。
        acceptance: 含工况与边界的验收条件。
        questions: 影响方向的待决问题，按优先级排序。
        limits: 输入端和板框边界。
        quantity: 本轮成品板数量，默认五块。
        routes: 候选路线，键为路线名称。
        selected: 已选择的路线，尚未决定时留空。
        reason: 选定路线的依据。
    """

    must_have: list[Name] = []
    acceptance: list[Name] = []
    questions: list[Name] = []
    limits: Limits = Limits()
    quantity: int = Field(default=5, gt=0, strict=True)
    routes: dict[Name, Route] = {}
    selected: Name | None = None
    reason: Name | None = None

    @model_validator(mode="after")
    def check_choice(self) -> "Proposal":
        """检查选择和计价来源。

        Returns:
            引用有效的方案输入。

        Raises:
            ValueError: 路线不存在、选择理由缺少对象或金额来源冲突。
        """
        if self.selected and self.selected not in self.routes:
            raise ValueError("选定的技术路线不存在。")
        if self.reason and not self.selected:
            raise ValueError("请为选择依据指定技术路线。")
        for name, route in self.routes.items():
            if route.assembly and (
                route.catalog or route.bom_per_board is not None or route.demand != Demand()
            ):
                raise ValueError(f"{name} 由模块组合推导工程需求与报价，请移除重复输入。")
            if route.catalog and route.bom_per_board is not None:
                raise ValueError(f"{name} 的估值和报价清单只能选用一项。")
        return self


def brainstorm(project: Path, task_id: str, goal: str, question: str | None = None) -> dict:
    """依据已有工程创建探索任务，--question 记录影响方向的首要问题。

    Args:
        project: 已初始化的产品根目录。
        task_id: 新任务编号。
        goal: 使用场景和目标。
        question: 最高优先级的待决问题，省略时从需求资料开始调查。

    Returns:
        任务目录、当前工程依据和待决问题。
    """
    context = get_project_context(project)
    proposal = Proposal(questions=[question] if question is not None else [])
    task = Task(
        id=task_id,
        title=goal,
        stage="brainstorm",
        status=State.ACTIVE,
        next_step="核对需求、工程约束和备选路线，运行 feasibility。",
    )
    documents = {
        "requirements.md": f"# {task.title}\n\n## 使用场景和范围\n\n## 已知依据与假设\n\n## 暂缓功能\n",
        "proposal.json": proposal.model_dump_json(indent=2) + "\n",
    }
    return publish_task(project, task, documents) | {"context": context, "next_question": question}


def _catalogs(
    project: Path,
    proposal: Proposal,
    online: bool,
    provider: Provider,
    assemblies: dict[str, Assembly],
) -> dict[str, Catalog]:
    """读取候选清单，联机时将所有路线的立创编号合并为一轮查询。

    Args:
        project: 产品根目录。
        proposal: 已校验的方案。
        online: 是否刷新为国内开放平台的实时数据。
        provider: 商城或贴装渠道。
        assemblies: 按路线解析的模块组合。

    Returns:
        按路线索引的本次报价，原清单保留在磁盘上。

    Raises:
        ValueError: 在线询价缺少有效人民币清单或报价身份不符。
    """
    catalogs = {
        key: Catalog.model_validate_json(local_file(project, route.catalog).read_bytes())
        for key, route in proposal.routes.items()
        if route.catalog
    }
    catalogs.update({key: item.catalog for key, item in assemblies.items()})
    return refresh_catalogs(catalogs, provider) if online else catalogs


def _estimate(route: Route, plan: CostPlan, quantity: int, catalog: Catalog | None) -> dict:
    """按采购快照核算，只有人工估值时保留已知成本和待询项。

    Args:
        route: 待比较路线。
        plan: 产品共用预算。
        quantity: 本批成品板数。
        catalog: 候选采购清单，未准备时为空。

    Returns:
        带来源、币种和预算差额的成本结果。
    """
    if catalog is not None:
        result = price_batch(catalog, None, quantity, None, plan.loss_percent, plan=plan)
        result["traces"] = catalog.traces
        return result
    amount = route.bom_per_board
    missing = ["采购清单、库存和整批报价"]
    issues = []
    remaining = None
    if amount is None:
        missing.append("单板物料估值")
    elif plan.bom_per_board is not None:
        remaining = plan.bom_per_board - amount
        if remaining < 0:
            issues.append(f"单板物料估值超过预算 {-remaining} {plan.currency}。")
    return {
        "basis": "estimate",
        "currency": plan.currency,
        "bom_per_board": str(amount) if amount is not None else None,
        "remaining": str(remaining) if remaining is not None else None,
        "missing": missing,
        "issues": issues,
    }


def _evaluate(
    proposal: Proposal,
    route: Route,
    plan: CostPlan,
    catalog: Catalog | None,
    assembly: Assembly | None,
) -> dict:
    """按一组相同的约束检查单条路线。

    Args:
        proposal: 本轮产品需求。
        route: 当前技术路线。
        plan: 统一币种和成本目标。
        catalog: 可选的采购清单。
        assembly: 该路线引用的模块组合，手工路线为空。

    Returns:
        工程余量、预算、风险、缺项和路线状态。
    """
    report = engineering_margins(proposal.limits, assembly.demand if assembly else route.demand)
    issues, missing = report["issues"], report["missing"]
    if route.features is None and proposal.must_have:
        missing.append("必需功能覆盖情况")
    elif route.features is not None:
        issues.extend(
            f"缺少必需功能 {name}。" for name in proposal.must_have if name not in route.features
        )
    cost = _estimate(route, plan, proposal.quantity, catalog)
    missing.extend(cost["missing"])
    issues.extend(cost["issues"])
    states = {cost.get("status", "missing")}
    if assembly:
        report["assembly"] = assembly.report
        states.add(assembly.report["status"])
        issues.extend(assembly.report["issues"])
        missing.extend(assembly.report["missing"])
    if issues:
        states.add("fail")
    if missing:
        states.add("missing")
    if route.risks:
        states.add("manual_review")
    return {
        **report,
        "status": combined_status(states),
        "solution": route.solution,
        "tradeoff": route.tradeoff,
        "risks": route.risks,
        "cost": cost,
    }


def feasibility(
    project: Path, task_id: str, online: bool = False, provider: Provider = Provider.LCSC
) -> dict:
    """比较探索任务的技术路线、工程余量和报价，--online 使用嘉立创国内接口。

    Args:
        project: 产品根目录。
        task_id: 含 proposal.json 的任务编号。
        online: 是否联网查询一次所有候选料号，默认使用本地清单。
        provider: 默认商城自购，代贴选 jlc-smt。

    Returns:
        已选或首选路线的状态和各候选的独立判据，手工估算标为待询。

    Raises:
        ValueError: 任务不存在、工程契约冲突或报价来源无效。
    """
    context = get_project_context(project, contract_names=("cost.json", "mechanical.json"))
    tasks = read_tasks(project)
    if task_id not in tasks:
        raise ValueError(f"找不到任务 {task_id}。")
    path = local_file(project, f"tasks/{task_id}/proposal.json")
    proposal = Proposal.model_validate_json(path.read_text(encoding="utf-8-sig"))
    contracts = context["contracts"]
    plan = CostPlan.model_validate(contracts.get("cost.json", {"currency": "CNY"}))
    if "mechanical.json" in contracts:
        mechanical = Mechanical.model_validate(contracts["mechanical.json"])
        for field in ("width_mm", "height_mm"):
            size = getattr(mechanical, field)
            if size is not None:
                limit = Decimal(str(size))
                requested = getattr(proposal.limits, field)
                setattr(proposal.limits, field, min(requested, limit) if requested else limit)
    assemblies = {
        name: assemble(
            project,
            AssemblyPlan.model_validate_json(local_file(project, route.assembly).read_bytes()),
        )
        for name, route in proposal.routes.items()
        if route.assembly
    }
    catalogs = _catalogs(project, proposal, online, provider, assemblies)
    if online:
        for assembly in assemblies.values():
            assembly.verify(project)
    reports = {
        name: _evaluate(proposal, route, plan, catalogs.get(name), assemblies.get(name))
        for name, route in proposal.routes.items()
    }
    missing = list(proposal.questions)
    if not proposal.must_have:
        missing.append("首版必需功能")
    if not proposal.acceptance:
        missing.append("验收工况和判据")
    if not proposal.routes:
        missing.append("候选技术路线")
    if proposal.selected and not proposal.reason:
        missing.append("选择依据")
    if not proposal.limits.supply_v:
        missing.append("供电电压")
    if not proposal.limits.peak_ma and not proposal.limits.power_mw:
        missing.append("峰值电流或平均功耗上限")
    if not proposal.limits.width_mm or not proposal.limits.height_mm:
        missing.append("板框空间")
    batch = plan.batches.get(proposal.quantity)
    if plan.bom_per_board is None and (batch is None or batch.limit is None):
        missing.append("成本目标")
    # 先排除硬冲突，优先依据完整的路线。相同状态沿用提出方案时的偏好顺序。
    priority = {"pass": 0, "manual_review": 1, "missing": 2, "fail": 3}
    candidates = [name for name, report in reports.items() if report["status"] != "fail"]
    recommended = min(candidates, key=lambda name: priority[reports[name]["status"]], default=None)
    focus = proposal.selected or recommended
    status = reports[focus]["status"] if focus else ("fail" if reports else "missing")
    return {
        "status": combined_status({status, "missing"} if missing else {status}),
        "goal": tasks[task_id].title,
        "quantity": proposal.quantity,
        "limits": proposal.limits.model_dump(mode="json"),
        "budget": plan.model_dump(mode="json"),
        "must_have": proposal.must_have,
        "acceptance": proposal.acceptance,
        "routes": reports,
        "missing": missing,
        "next_question": proposal.questions[0] if proposal.questions else None,
        "recommended": recommended,
        "selected": proposal.selected,
        "reason": proposal.reason,
    }
