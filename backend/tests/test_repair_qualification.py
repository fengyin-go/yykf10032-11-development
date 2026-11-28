"""接单资质核验测试：人员、设备工种、有效考核三者匹配，凭据、撤销、交接、改派。"""
from __future__ import annotations

import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app.seed


def _canonical_store():
    """服务层在导入时绑定了 app.store.store；其他用例可能 reload 过，这里取服务实际用的那份。"""
    import app.services.base as base

    return base.store


def _reset():
    # 维修单里带凭据 / 核验 / 交接三个嵌套列表，必须深拷贝，否则跨用例串状态。
    _canonical_store()._tables = copy.deepcopy(app.seed.SEED_ROWS)


def _service(name: str):
    from app.services import service_for
    return service_for(name)


# 配电柜维修单 id=9，设备 EQUI-0005，所需工种「电工」
REPAIR_ID = 9
# 陈电工 hold 电工证（培训 9），赵电工 hold 电工证（培训 10）
CHEN_TRAINING = 9
ZHAO_TRAINING = 10


class TestAcceptQualification:
    def test_qualified_electrician_accepts(self):
        _reset()
        ro = _service("repair_order")
        entry, message = ro.run_action(REPAIR_ID, "接单维修")
        assert entry is not None
        assert entry["status"] == "维修中"
        assert entry["维修人员"] == "陈电工"
        credentials = entry["接单资格凭据"]
        assert len(credentials) == 1
        assert credentials[0]["资质工种"] == "电工"
        assert credentials[0]["资质编号"] == CHEN_TRAINING
        assert credentials[0]["维修归属"] == "维修二组/陈电工"
        assert credentials[0]["状态"] == "有效"
        assert "RC-" in credentials[0]["凭据编号"]
        assert "接单资格核验通过" in message

    def test_unqualified_person_rejected(self):
        _reset()
        ro = _service("repair_order")
        entry, message = ro.run_action(REPAIR_ID, "接单维修", person="孙七")
        assert entry is None
        assert "电工" in message
        # 孙七只有机修/焊接资质
        assert "缺少" in message or "不可用" in message
        raw = _canonical_store().find("repair_order", REPAIR_ID)
        assert raw["status"] == "待接单"
        assert not raw.get("接单资格凭据")

    def test_missing_trade_has_no_qualification(self):
        _reset()
        ro = _service("repair_order")
        entry, message = ro.run_action(REPAIR_ID, "接单维修", person="王五")
        assert entry is None
        assert "缺少" in message and "电工" in message

    def test_wrong_trade_credential_does_not_count(self):
        """只有机修资质的人不能接电工工单，即使有有效机修证件。"""
        _reset()
        ro = _service("repair_order")
        # 周八有机修资质，但没有电工资质
        entry, message = ro.run_action(REPAIR_ID, "接单维修", person="周八")
        assert entry is None
        assert "电工" in message

    def test_pending_training_not_accepted(self):
        """考核结果尚未签认（待签认）不能形成接单资格。"""
        _reset()
        # 吴九 在培训 2 有机修（待签认），不能接机修单 2
        ro = _service("repair_order")
        entry, message = ro.run_action(2, "接单维修", person="吴九")
        assert entry is None
        assert "不可用" in message or "缺少" not in message
        # 确认原因包含待签认/未生效
        assert "签认" in message or "生效" in message


class TestCredentialRevocation:
    def test_revoke_invalidates_inflight_credential(self):
        _reset()
        ro = _service("repair_order")
        tr = _service("training")
        ro.run_action(REPAIR_ID, "接单维修")
        entry, message = tr.run_action(CHEN_TRAINING, "撤销资格", remark="复审未通过")
        assert entry["status"] == "已撤销"
        assert "在途接单凭据失效" in message

        detail = ro.get_entry(REPAIR_ID)
        assert detail["接单资格状态"] == "资格失效"
        assert "撤销" in detail["资格失效原因"]
        credential = detail["接单资格凭据"][0]
        assert credential["状态"] == "已失效"
        assert "撤销" in credential["失效原因"]

    def test_revoked_cannot_start_work(self):
        _reset()
        ro = _service("repair_order")
        tr = _service("training")
        ro.run_action(REPAIR_ID, "接单维修")
        tr.run_action(CHEN_TRAINING, "撤销资格")
        entry, message = ro.run_action(REPAIR_ID, "开始作业")
        assert entry is None
        assert "不能开始作业" in message
        assert "交接" in message or "改派" in message

    def test_revoked_cannot_accept_again(self):
        _reset()
        ro = _service("repair_order")
        tr = _service("training")
        tr.run_action(CHEN_TRAINING, "撤销资格")
        entry, message = ro.run_action(REPAIR_ID, "接单维修")
        assert entry is None
        assert "撤销" in message or "不可用" in message

    def test_expired_credential_rejected(self):
        """有效期已过时，即使状态合格也不能接单。"""
        _reset()
        training = _canonical_store().find("training", CHEN_TRAINING)
        training["有效期至"] = "2020-01-01"
        ro = _service("repair_order")
        entry, message = ro.run_action(REPAIR_ID, "接单维修")
        assert entry is None
        assert "过期" in message


class TestHandover:
    def test_handover_after_revocation_preserves_history(self):
        _reset()
        ro = _service("repair_order")
        tr = _service("training")
        ro.run_action(REPAIR_ID, "接单维修")
        tr.run_action(CHEN_TRAINING, "撤销资格")

        entry, message = ro.run_action(REPAIR_ID, "安排交接", person="赵电工")
        assert entry is not None
        assert entry["维修人员"] == "赵电工"
        assert entry["status"] == "维修中"

        credentials = entry["接单资格凭据"]
        assert len(credentials) == 2
        assert credentials[0]["维修人员"] == "陈电工"
        assert credentials[0]["状态"] == "已失效"
        assert credentials[1]["维修人员"] == "赵电工"
        assert credentials[1]["状态"] == "有效"
        assert credentials[1]["资质编号"] == ZHAO_TRAINING

        record = entry["交接记录"][-1]
        assert record["原维修人员"] == "陈电工"
        assert record["接收人员"] == "赵电工"
        assert record["原凭据"] == credentials[0]["凭据编号"]
        assert record["新凭据"] == credentials[1]["凭据编号"]
        # 原单核验经过仍在
        assert any(log["动作"] == "资质撤销联动" for log in entry["接单核验记录"])

    def test_handover_requires_qualified_target(self):
        _reset()
        ro = _service("repair_order")
        tr = _service("training")
        ro.run_action(REPAIR_ID, "接单维修")
        tr.run_action(CHEN_TRAINING, "撤销资格")
        entry, message = ro.run_action(REPAIR_ID, "安排交接", person="孙七")
        assert entry is None
        assert "交接对象资格核验未通过" in message

    def test_start_work_after_handover(self):
        _reset()
        ro = _service("repair_order")
        tr = _service("training")
        ro.run_action(REPAIR_ID, "接单维修")
        tr.run_action(CHEN_TRAINING, "撤销资格")
        ro.run_action(REPAIR_ID, "安排交接", person="赵电工")
        entry, message = ro.run_action(REPAIR_ID, "开始作业")
        assert entry is not None
        assert "RC-" in message
        assert entry["维修人员"] == "赵电工"


class TestReassignment:
    def test_reassign_to_other_qualified_person(self):
        _reset()
        ro = _service("repair_order")
        tr = _service("training")
        ro.run_action(REPAIR_ID, "接单维修")
        tr.run_action(CHEN_TRAINING, "撤销资格")

        entry, message = ro.run_action(REPAIR_ID, "改派人员", person="赵电工")
        assert entry is not None
        assert entry["维修人员"] == "赵电工"
        assert entry["status"] == "待接单"
        # 原凭据在撤销时已标记失效，改派后仍保留原凭据和改派凭据
        assert len(entry["接单资格凭据"]) == 2
        assert entry["接单资格凭据"][0]["状态"] == "已失效"
        assert entry["交接记录"][-1]["类型"] == "改派人员"
        assert entry["交接记录"][-1]["新凭据"] == entry["接单资格凭据"][1]["凭据编号"]

    def test_reassign_then_accept(self):
        _reset()
        ro = _service("repair_order")
        tr = _service("training")
        ro.run_action(REPAIR_ID, "接单维修")
        tr.run_action(CHEN_TRAINING, "撤销资格")
        ro.run_action(REPAIR_ID, "改派人员", person="赵电工")
        entry, message = ro.run_action(REPAIR_ID, "接单维修")
        assert entry is not None
        assert entry["status"] == "维修中"
        # 原凭据 + 改派凭据 + 重新接单凭据
        assert len(entry["接单资格凭据"]) == 3

    def test_reassign_rejects_unqualified(self):
        _reset()
        ro = _service("repair_order")
        tr = _service("training")
        ro.run_action(REPAIR_ID, "接单维修")
        tr.run_action(CHEN_TRAINING, "撤销资格")
        entry, message = ro.run_action(REPAIR_ID, "改派人员", person="王五")
        assert entry is None
        assert "改派对象资格核验未通过" in message


class TestTrainingQualificationView:
    def test_training_detail_exposes_expiry_and_status(self):
        _reset()
        tr = _service("training")
        tr.run_action(CHEN_TRAINING, "撤销资格")
        detail = tr.get_entry(CHEN_TRAINING)
        assert detail["有效期至"] == "2027-06-30"
        assert detail["status"] == "已撤销"
        assert "撤销时间" in detail

    def test_revoke_draft_rejected(self):
        _reset()
        tr = _service("training")
        entry, message = tr.run_action(1, "撤销资格")
        assert entry is None
        assert "无需撤销" in message


class TestAcceptAssigneeOverride:
    def test_accept_as_different_qualified_person(self):
        """待接单的电工单可以由另一位持证电工接单。"""
        _reset()
        ro = _service("repair_order")
        entry, message = ro.run_action(REPAIR_ID, "接单维修", person="赵电工")
        assert entry is not None
        assert entry["维修人员"] == "赵电工"
        assert entry["接单资格凭据"][0]["资质编号"] == ZHAO_TRAINING
