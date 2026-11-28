"""维修派单领域服务：接单前核验工种资质并留下资格凭据，失去资格时交接或改派。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.data_flow import run_all_flows_for_module
from app.services.qualification import (
    active_credential,
    build_credential,
    credential_live_status,
    evaluate_person_for_repair,
    now_text,
    required_trade_for_repair,
)
from app.store import store


class RepairOrderService(BaseModuleService):
    MODULE = "repair_order"
    ENTITY = "维修单"
    OPERATION_TERM = "接单维修"
    LIST_FIELDS = ["关联故障", "维修班组", "维修人员", "派单时间", "预计完成", "实际完成", "维修费用", "备注说明"]
    REQUIRED_FIELDS = ["关联故障", "维修班组", "维修人员"]
    STATUS_ORDER = ["草稿", "待接单", "维修中", "已完工"]
    ACTION_RULES = {
        "接单维修": "维修中",
        "申请配件": "待接单",
        "完工汇报": "已完工",
        "开始作业": "维修中",
        "安排交接": "待接单",
        "改派人员": "待接单",
        "核验资质": "待接单",
    }
    NEGATIVE_ACTIONS = ["申请配件", "安排交接", "改派人员"]

    # ------------------------------------------------------------------
    # 查询：让原维修单详情页能直接看到资格凭据、核验经过和交接记录
    # ------------------------------------------------------------------
    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = super().get_entry(entry_id)
        if entry is None:
            return None
        return self._decorate(dict(entry))

    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        items, total = super().list_entries(**kwargs)
        return [self._decorate(dict(item)) for item in items], total

    def _decorate(self, entry: dict[str, Any]) -> dict[str, Any]:
        _, trade = required_trade_for_repair(entry)
        entry["所需工种"] = trade
        credential = active_credential(entry)
        if credential is None:
            entry["接单资格状态"] = "未核验"
            entry["资格失效原因"] = ""
        else:
            ok, reasons = credential_live_status(credential)
            entry["接单资格状态"] = "资格有效" if ok else "资格失效"
            entry["资格失效原因"] = "" if ok else "；".join(reasons)
        entry["当前人员资格"] = evaluate_person_for_repair(
            entry, str(entry.get("维修人员") or ""))
        return entry

    # ------------------------------------------------------------------
    # 动作
    # ------------------------------------------------------------------
    def run_action(
        self,
        entry_id: int,
        action: str,
        *,
        person: str | None = None,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        # 动作必须写在仓库里的原始行上；get_entry 返回的是带派生字段的副本。
        raw = store.find(self.MODULE, entry_id)
        if raw is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        entry = self._decorate(dict(raw))

        if action == "接单维修":
            result, message = self._accept(raw, entry, person)
        elif action == "开始作业":
            result, message = self._start_work(raw, entry, person)
        elif action == "安排交接":
            result, message = self._handover(raw, entry, person, remark)
        elif action == "改派人员":
            result, message = self._reassign(raw, entry, person, remark)
        elif action == "核验资质":
            result, message = self._verify(raw, entry, person)
        else:
            result, message = super().run_action(entry_id, action, person=person, remark=remark)
            if result is not None and action == "完工汇报":
                downstream = run_all_flows_for_module(self.MODULE, result)
                if downstream:
                    message += f"，已联动触发{len(downstream)}条跨模块数据流"
        if result is None:
            return None, message
        return self._decorate(dict(result)), message

    # ------------------------------------------------------------------
    # 接单维修：必须匹配维修人员、设备工种和有效考核
    # ------------------------------------------------------------------
    def _accept(
        self,
        raw: dict[str, Any],
        entry: dict[str, Any],
        person: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if str(entry.get("status")) == "已完工":
            return None, "维修单已完工，不能重复接单"
        if str(entry.get("status")) == "维修中":
            existing = active_credential(entry)
            if existing is None:
                return None, "维修单已在维修中且无有效凭据，请先核验资质或安排交接"
        assignee = str(person or entry.get("维修人员") or "").strip()
        existing = active_credential(entry)
        if str(entry.get("status")) == "维修中" and existing is not None:
            live, _ = credential_live_status(existing)
            if live and str(existing.get("维修人员") or "") == assignee:
                return None, (
                    f"维修单已由 {assignee} 持凭据 {existing.get('凭据编号')} 接单，无需重复接单"
                )
            if live:
                return None, (
                    f"维修单正在由 {existing.get('维修人员')} 维修中，"
                    f"如需换人请使用「改派人员」或「安排交接」"
                )

        check = evaluate_person_for_repair(entry, assignee)
        self._log(raw, entry, "接单核验", assignee, "通过" if check["ok"] else "未通过", check["message"])
        if not check["ok"]:
            raw["接单资格状态"] = "资格不通过"
            raw["pending"] = True
            return None, check["message"]

        credential = build_credential(entry, assignee, check["training"])
        raw.setdefault("接单资格凭据", []).append(credential)
        raw["维修人员"] = assignee
        raw["status"] = "维修中"
        raw["pending"] = False
        raw["abnormal"] = False
        raw["接单资格状态"] = "资格有效"
        raw["资格失效原因"] = ""
        return raw, (
            f"接单资格核验通过：{credential['凭据编号']}，"
            f"{assignee} 持「{credential['资质工种']}」证（有效期至 {credential['有效期至']}），"
            f"已接单进入维修中"
        )

    def _verify(
        self,
        raw: dict[str, Any],
        entry: dict[str, Any],
        person: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        assignee = str(person or entry.get("维修人员") or "").strip()
        check = evaluate_person_for_repair(entry, assignee)
        self._log(raw, entry, "资格复核", assignee, "通过" if check["ok"] else "未通过", check["message"])
        return raw, check["message"]

    # ------------------------------------------------------------------
    # 开始作业：按接单资格凭据核对，凭据失效就必须改派/交接
    # ------------------------------------------------------------------
    def _start_work(
        self,
        raw: dict[str, Any],
        entry: dict[str, Any],
        person: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        assignee = str(person or entry.get("维修人员") or "").strip()
        if str(entry.get("status")) == "已完工":
            return None, "维修单已完工，不能开始作业"
        if str(entry.get("status")) != "维修中":
            return None, "维修单尚未接单或改派待接单，不能开始作业"
        if assignee != str(entry.get("维修人员") or "").strip():
            return None, f"开始作业的人员 {assignee} 不是本单当前维修人员"

        credential = active_credential(entry)
        if credential is None:
            return None, "本维修单尚无接单资格凭据，请先核验资质并接单"

        ok, reasons = credential_live_status(credential)
        self._log(
            raw, entry, "作业资格核对", assignee,
            "通过" if ok else "未通过",
            "凭据有效" if ok else "；".join(reasons),
        )
        if not ok:
            raw.setdefault("接单核验记录", []).append({
                "时间": now_text(),
                "动作": "开始作业拦截",
                "人员": assignee,
                "结果": "拦截",
                "凭据编号": credential.get("凭据编号", ""),
                "说明": "；".join(reasons),
            })
            return None, (
                f"接单资格凭据 {credential.get('凭据编号')} 已不可用：{'；'.join(reasons)}。"
                f"不能开始作业，请从原维修单安排交接或改派"
            )

        raw["status"] = "维修中"
        raw["pending"] = False
        raw["接单资格状态"] = "资格有效"
        return raw, (
            f"凭据 {credential.get('凭据编号')} 核验有效，"
            f"{assignee} 持「{credential.get('资质工种')}」证（有效期至 {credential.get('有效期至')}），已开始作业"
        )

    # ------------------------------------------------------------------
    # 安排交接：失去资格时把原维修单在班组内交给另一位持证人员
    # ------------------------------------------------------------------
    def _handover(
        self,
        raw: dict[str, Any],
        entry: dict[str, Any],
        person: str | None = None,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if str(entry.get("status")) != "维修中":
            return None, "只有维修中的单据可以安排交接"
        current = str(entry.get("维修人员") or "").strip()
        handover_to = str(person or "").strip()
        if not handover_to:
            return None, "安排交接需要指定接收人员"
        if handover_to == current:
            return None, "交接接收人员不能与当前维修人员相同"

        check = evaluate_person_for_repair(entry, handover_to)
        self._log(raw, entry, "交接核验", handover_to, "通过" if check["ok"] else "未通过", check["message"])
        if not check["ok"]:
            return None, f"交接对象资格核验未通过：{check['message']}"

        previous = active_credential(entry)
        if previous is not None and str(previous.get("状态")) == "有效":
            previous["状态"] = "已交接"
            previous["失效原因"] = f"安排交接给 {handover_to}"
            previous["失效时间"] = now_text()

        credential = build_credential(entry, handover_to, check["training"], way="安排交接")
        raw.setdefault("接单资格凭据", []).append(credential)
        record = {
            "时间": now_text(),
            "类型": "安排交接",
            "原维修人员": current,
            "接收人员": handover_to,
            "原凭据": previous.get("凭据编号") if previous else "",
            "新凭据": credential["凭据编号"],
            "原资质编号": previous.get("资质编号") if previous else None,
            "新资质编号": credential["资质编号"],
            "说明": str(remark or "原持证人员资格失效，班组内安排交接"),
        }
        raw.setdefault("交接记录", []).append(record)
        raw["维修人员"] = handover_to
        raw["接单资格状态"] = "资格有效"
        raw["资格失效原因"] = ""
        raw["pending"] = False
        return raw, (
            f"已安排交接：{current} → {handover_to}，"
            f"新凭据 {credential['凭据编号']}，原凭据 {record['原凭据'] or '无'} 保留在核验经过中"
        )

    # ------------------------------------------------------------------
    # 改派人员：失去资格且班组内无人可接时，改派到其他维修人员
    # ------------------------------------------------------------------
    def _reassign(
        self,
        raw: dict[str, Any],
        entry: dict[str, Any],
        person: str | None = None,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if str(entry.get("status")) not in ("维修中", "待接单"):
            return None, "只有维修中或待接单的单据可以改派"
        target = str(person or "").strip()
        if not target:
            return None, "改派人员需要指定新的维修人员"
        if target == str(entry.get("维修人员") or "").strip():
            return None, "改派人员不能与当前维修人员相同"

        check = evaluate_person_for_repair(entry, target)
        self._log(raw, entry, "改派核验", target, "通过" if check["ok"] else "未通过", check["message"])
        if not check["ok"]:
            return None, f"改派对象资格核验未通过：{check['message']}"

        previous = active_credential(entry)
        previous_person = str(entry.get("维修人员") or "").strip()
        if previous is not None and str(previous.get("状态")) == "有效":
            previous["状态"] = "已改派"
            previous["失效原因"] = f"改派给 {target}"
            previous["失效时间"] = now_text()

        credential = build_credential(entry, target, check["training"], way="改派人员")
        raw.setdefault("接单资格凭据", []).append(credential)
        record = {
            "时间": now_text(),
            "类型": "改派人员",
            "原维修人员": previous_person,
            "接收人员": target,
            "原凭据": previous.get("凭据编号") if previous else "",
            "新凭据": credential["凭据编号"],
            "原资质编号": previous.get("资质编号") if previous else None,
            "新资质编号": credential["资质编号"],
            "说明": str(remark or "原持证人员资格失效，改派其他持证人员"),
        }
        raw.setdefault("交接记录", []).append(record)
        raw["维修人员"] = target
        raw["维修班组"] = self._team_for(target) or entry.get("维修班组", "")
        raw["status"] = "待接单"
        raw["pending"] = True
        raw["接单资格状态"] = "待重新接单"
        raw["资格失效原因"] = ""
        return raw, (
            f"已改派：{previous_person} → {target}（{raw['维修班组']}），"
            f"新凭据 {credential['凭据编号']} 待重新接单，原单核验经过完整保留"
        )

    def _team_for(self, person: str) -> str:
        """按人员历史维修单推断所属班组，找不到时返回空串。"""
        from app.store import store

        for row in store.rows("repair_order"):
            if str(row.get("维修人员") or "").strip() == person:
                team = str(row.get("维修班组") or "").strip()
                if team:
                    return team
        for row in store.rows("training"):
            from app.services.qualification import person_in_participants

            if person_in_participants(row.get("参训人员"), person):
                team = str(row.get("培训对象") or "").strip()
                if team and team not in ("全体人员", "操作人员", "仓储人员"):
                    return team
        return ""

    def _log(
        self,
        raw: dict[str, Any],
        entry: dict[str, Any],
        action: str,
        person: str,
        result: str,
        note: str,
    ) -> None:
        raw.setdefault("接单核验记录", []).append({
            "时间": now_text(),
            "动作": action,
            "人员": person,
            "结果": result,
            "所需工种": required_trade_for_repair(entry)[1],
            "说明": note,
        })
