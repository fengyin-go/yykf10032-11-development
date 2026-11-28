"""接单资质核验：把人员培训里的工种考核结果换算成接单资格，并生成可核对的凭据。

这里集中维护三件事：
1. 设备需要什么工种（设备台账的「所需工种」）；
2. 某个维修人员在某工种上有没有有效考核（人员培训的合格、有效期、未撤销）；
3. 一次接单留下的资格凭据快照，以及凭据在后续时点是否仍然有效。
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from app.store import store

# 培训记录只有处于「已签认」才代表考核结果已经生效；撤销后变为「已撤销」。
VALID_TRAINING_STATUS = "已签认"
REVOKED_TRAINING_STATUS = "已撤销"


def today() -> date:
    return date.today()


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _parse_date(value: Any) -> date | None:
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def person_tokens(raw: Any) -> list[str]:
    text = str(raw or "").strip()
    if not text:
        return []
    return [token for token in re.split(r"[、,，;；/\s]+", text) if token]


def person_in_participants(raw: Any, person: str) -> bool:
    """参训人员字段既支持「孙七、吴九」这种分隔写法，也兼容历史数据里的连写。"""
    person = str(person or "").strip()
    if not person:
        return False
    if person in person_tokens(raw):
        return True
    return person in str(raw or "")


def resolve_equipment_for_repair(repair_entry: dict[str, Any]) -> dict[str, Any] | None:
    """维修单的「关联故障」存的是设备编号；兼容按故障单 id 关联的历史数据。"""
    code = str(repair_entry.get("关联故障") or "").strip()
    if not code:
        return None
    for row in store.rows("equipment"):
        if str(row.get("设备编号", "")).strip() == code:
            return row
    if code.isdigit():
        fault = store.find("fault_report", int(code))
        if fault is not None:
            device = str(fault.get("故障设备") or "").strip()
            for row in store.rows("equipment"):
                if str(row.get("设备编号", "")).strip() == device:
                    return row
    return None


def required_trade_for_repair(repair_entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    equipment = resolve_equipment_for_repair(repair_entry)
    if equipment is None:
        return None, ""
    return equipment, str(equipment.get("所需工种") or "").strip()


def _evaluate_training_record(row: dict[str, Any], as_of: date | None = None) -> tuple[bool, list[str]]:
    """单条培训记录是否构成有效考核。"""
    reasons: list[str] = []
    status = str(row.get("status") or "")
    if status != VALID_TRAINING_STATUS:
        if status == REVOKED_TRAINING_STATUS:
            reasons.append("培训资质已撤销")
        else:
            reasons.append(f"培训状态为「{status or '未知'}」，尚未生效")
    if "合格" not in str(row.get("是否合格") or ""):
        reasons.append("考核结果未合格")
    if not str(row.get("考核成绩") or "").strip():
        reasons.append("缺少考核成绩")
    expiry = _parse_date(row.get("有效期至"))
    if expiry is None:
        reasons.append("缺少资质有效期")
    elif expiry < (as_of or today()):
        reasons.append(f"资质已于 {expiry.isoformat()} 过期")
    return (not reasons), reasons


def training_records_for(person: str, trade: str) -> list[dict[str, Any]]:
    return [
        row for row in store.rows("training")
        if str(row.get("资质工种") or "").strip() == trade
        and person_in_participants(row.get("参训人员"), person)
    ]


def evaluate_person_for_repair(
    repair_entry: dict[str, Any],
    person: str,
    *,
    as_of: date | None = None,
) -> dict[str, Any]:
    """核验某维修人员能否接这张维修单：人员、设备工种、有效考核三者都要匹配。"""
    person = str(person or "").strip()
    equipment, trade = required_trade_for_repair(repair_entry)
    equipment_code = str(equipment.get("设备编号") or "") if equipment else str(repair_entry.get("关联故障") or "")
    equipment_name = str(equipment.get("设备名称") or "") if equipment else ""

    result: dict[str, Any] = {
        "ok": False,
        "person": person,
        "equipment": equipment_code,
        "equipment_name": equipment_name,
        "required_trade": trade,
        "training": None,
        "candidates": [],
        "reasons": [],
        "message": "",
    }

    if not person or person == "待分配":
        result["reasons"] = ["维修单尚未指定维修人员"]
        result["message"] = "接单资格核验未通过：维修单尚未指定维修人员"
        return result
    if equipment is None:
        result["reasons"] = ["维修单关联的设备不存在，无法确定所需工种"]
        result["message"] = "接单资格核验未通过：未找到关联设备，无法匹配设备工种"
        return result
    if not trade:
        result["reasons"] = [f"设备 {equipment_code} 未登记所需工种"]
        result["message"] = f"接单资格核验未通过：设备 {equipment_code} 未登记所需工种"
        return result

    candidates = training_records_for(person, trade)
    evaluated: list[dict[str, Any]] = []
    chosen: dict[str, Any] | None = None
    for row in candidates:
        ok, reasons = _evaluate_training_record(row, as_of)
        evaluated.append({
            "id": row.get("id"),
            "培训主题": row.get("培训主题"),
            "资质工种": row.get("资质工种"),
            "考核成绩": row.get("考核成绩"),
            "是否合格": row.get("是否合格"),
            "有效期至": row.get("有效期至"),
            "status": row.get("status"),
            "ok": ok,
            "reasons": reasons,
        })
        if ok and chosen is None:
            chosen = row
    result["candidates"] = evaluated

    if chosen is not None:
        result["ok"] = True
        result["training"] = chosen
        result["message"] = (
            f"{person} 具备设备 {equipment_code} 所需的「{trade}」工种资格："
            f"培训记录 {chosen.get('id')}，考核成绩 {chosen.get('考核成绩')}，"
            f"有效期至 {chosen.get('有效期至')}"
        )
        return result

    if not evaluated:
        existing_trades = sorted({
            str(row.get("资质工种") or "").strip()
            for row in store.rows("training")
            if person_in_participants(row.get("参训人员"), person)
            and str(row.get("资质工种") or "").strip()
        })
        suffix = f"（该人员现有工种：{'、'.join(existing_trades)}）" if existing_trades else ""
        result["reasons"] = [f"缺少所需工种「{trade}」资格：未找到该工种的培训考核记录{suffix}"]
        result["message"] = f"{person} 缺少所需工种「{trade}」资格{suffix}"
        return result

    reasons = "；".join(
        f"培训记录 {item['id']}：{'、'.join(item['reasons'])}"
        for item in evaluated
    )
    result["reasons"] = [reasons]
    result["message"] = f"{person} 的「{trade}」资格不可用：{reasons}"
    return result


def build_credential(
    repair_entry: dict[str, Any],
    person: str,
    training_row: dict[str, Any],
    *,
    way: str = "接单维修",
    as_of: date | None = None,
) -> dict[str, Any]:
    """生成一份接单资格凭据：人员权限、维修归属和证书核验经过都留在里面。"""
    equipment, trade = required_trade_for_repair(repair_entry)
    repair_id = int(repair_entry.get("id", 0))
    existing = repair_entry.get("接单资格凭据") or []
    seq = len(existing) + 1
    credential = {
        "凭据编号": f"RC-{repair_id:04d}-{seq:02d}",
        "维修单": repair_id,
        "维修人员": person,
        "维修班组": repair_entry.get("维修班组", ""),
        "设备编号": str(equipment.get("设备编号") if equipment else repair_entry.get("关联故障", "")),
        "设备名称": str(equipment.get("设备名称") if equipment else ""),
        "所需工种": trade,
        "资质编号": training_row.get("id"),
        "培训主题": training_row.get("培训主题", ""),
        "资质工种": training_row.get("资质工种", ""),
        "考核成绩": training_row.get("考核成绩", ""),
        "是否合格": training_row.get("是否合格", ""),
        "有效期至": training_row.get("有效期至", ""),
        "核验方式": way,
        "核验时间": now_text(),
        "核验结果": "有效",
        "状态": "有效",
        "维修归属": f"{repair_entry.get('维修班组', '')}/{person}",
    }
    return credential


def credential_live_status(
    credential: dict[str, Any],
    *,
    as_of: date | None = None,
) -> tuple[bool, list[str]]:
    """按当前时点重新核对凭据引用的培训资质是否仍然有效。"""
    status = str(credential.get("状态") or "")
    if status in ("已交接", "已改派"):
        return False, [f"凭据已{status}"]
    if status == "已失效":
        return False, [str(credential.get("失效原因") or "凭据已失效")]
    training = store.find("training", int(credential.get("资质编号") or 0))
    if training is None:
        return False, ["凭据引用的培训记录不存在"]
    if str(training.get("资质工种") or "") != str(credential.get("所需工种") or ""):
        return False, ["凭据引用的工种与维修单要求不一致"]
    ok, reasons = _evaluate_training_record(training, as_of)
    return ok, reasons


def active_credential(repair_entry: dict[str, Any]) -> dict[str, Any] | None:
    credentials = repair_entry.get("接单资格凭据") or []
    for item in reversed(credentials):
        if str(item.get("状态") or "") in ("有效", "已失效"):
            return item
    return None


def invalidate_credentials_for_training(training_id: int) -> list[dict[str, Any]]:
    """培训资质撤销后，把仍在途的接单凭据标记为失效，并留下核验经过。"""
    affected: list[dict[str, Any]] = []
    for repair in store.rows("repair_order"):
        for credential in repair.get("接单资格凭据") or []:
            if int(credential.get("资质编号") or 0) != int(training_id):
                continue
            if str(credential.get("状态") or "") != "有效":
                continue
            credential["状态"] = "已失效"
            credential["失效原因"] = "培训资质已撤销"
            credential["失效时间"] = now_text()
            repair.setdefault("接单核验记录", []).append({
                "时间": now_text(),
                "动作": "资质撤销联动",
                "人员": credential.get("维修人员", ""),
                "凭据编号": credential.get("凭据编号", ""),
                "结果": "失效",
                "说明": f"培训记录 {training_id} 撤销，凭据停止用于开始作业",
            })
            affected.append(credential)
    return affected
