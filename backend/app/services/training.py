"""人员培训领域服务：考核结果形成工种资格，撤销即失效并联动在途接单凭据。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.data_flow import run_all_flows_for_module
from app.services.qualification import (
    REVOKED_TRAINING_STATUS,
    invalidate_credentials_for_training,
    now_text,
)


class TrainingService(BaseModuleService):
    MODULE = "training"
    ENTITY = "培训记录"
    OPERATION_TERM = "签认培训"
    LIST_FIELDS = ["培训主题", "培训对象", "培训日期", "培训讲师", "参训人员", "考核成绩", "是否合格", "资质工种",
                   "有效期至", "备注说明"]
    REQUIRED_FIELDS = ["培训主题", "培训对象", "培训日期"]
    STATUS_ORDER = ["草稿", "待签认", "已签认", "已归档"]
    ACTION_RULES = {
        "签认培训": "已签认",
        "补考安排": "待签认",
        "归档记录": "已归档",
        "撤销资格": REVOKED_TRAINING_STATUS,
    }
    NEGATIVE_ACTIONS = ["补考安排", "撤销资格"]

    def run_action(
        self,
        entry_id: int,
        action: str,
        *,
        person: str | None = None,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action == "撤销资格":
            return self._revoke(entry_id, remark)
        return super().run_action(entry_id, action, person=person, remark=remark)

    def _revoke(self, entry_id: int, remark: str | None) -> tuple[dict[str, Any] | None, str]:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"培训记录 {entry_id} 不存在或已归档"
        if str(entry.get("status")) == REVOKED_TRAINING_STATUS:
            return None, "该培训资质已撤销，无需重复操作"
        if str(entry.get("status")) == "草稿":
            return None, "草稿状态的培训尚未生效，无需撤销"

        previous = str(entry.get("status") or "")
        entry["status"] = REVOKED_TRAINING_STATUS
        entry["pending"] = False
        entry["abnormal"] = True
        entry["撤销时间"] = now_text()
        entry["撤销说明"] = str(remark or "培训主管撤销该工种资质")
        entry["原状态"] = previous

        affected = invalidate_credentials_for_training(entry_id)
        message = f"已撤销培训记录 {entry_id} 的「{entry.get('资质工种', '')}」资格"
        if affected:
            repairs = sorted({str(item.get("维修单")) for item in affected})
            message += (
                f"，联动 {len(affected)} 份在途接单凭据失效"
                f"（维修单 {'、'.join(repairs)}），这些凭据不能再用于开始作业"
            )
        return entry, message
