"""Category grouping, movement, and compatibility with existing history."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from dbgpt.storage.chat_history.chat_history_db import ChatHistoryEntity
from dbgpt.storage.metadata import DatabaseManager, Model
from dbgpt_serve.conversation.api import endpoints
from dbgpt_serve.conversation.models.categories import (
    ConversationCategoryDao,
    ConversationCategoryEntity,
    ConversationCategoryMemberEntity,
    ConversationCategorySettingsEntity,
)


class ConversationCategoryTest(unittest.TestCase):
    def test_category_routes_and_existing_conversations(self):
        with tempfile.TemporaryDirectory() as dirname:
            manager = DatabaseManager()
            manager.init_db("sqlite:///" + (Path(dirname) / "metadata.db").as_posix())
            try:
                Model.metadata.create_all(
                    manager.engine,
                    tables=[
                        ChatHistoryEntity.__table__,
                        ConversationCategoryEntity.__table__,
                        ConversationCategoryMemberEntity.__table__,
                        ConversationCategorySettingsEntity.__table__,
                    ],
                )
                dao = ConversationCategoryDao(manager)
                with manager.session() as session:
                    for i in range(15):
                        session.add(
                            ChatHistoryEntity(
                                conv_uid=f"existing-{i}",
                                chat_mode="chat_react_agent",
                                summary=f"Analysis {i}",
                            )
                        )
                    session.add(
                        ChatHistoryEntity(
                            conv_uid="other", chat_mode="chat_normal", summary="Other"
                        )
                    )
                app = FastAPI()
                app.include_router(endpoints.router, prefix="/api/v1/chat/dialogue")
                app.dependency_overrides[endpoints.check_api_key] = lambda: None
                prefix = "/api/v1/chat/dialogue/categories"
                with patch.object(
                    endpoints, "ConversationCategoryDao", return_value=dao
                ):
                    with TestClient(app) as client:
                        tree = client.get(prefix + "/tree").json()["data"]
                        self.assertEqual(len(tree["conversations"]), 15)
                        default_id = tree["default_category_id"]
                        self.assertEqual(
                            tree["categories"], [{"id": default_id, "name": "默认分类"}]
                        )
                        self.assertTrue(
                            all(
                                c["category_id"] == default_id
                                for c in tree["conversations"]
                            )
                        )
                        default_rename = client.put(
                            f"{prefix}/{default_id}", json={"name": "我的任务"}
                        ).json()
                        self.assertTrue(default_rename["success"])
                        self.assertEqual(dao.get_tree().categories[0].name, "我的任务")
                        created = client.post(prefix, json={"name": "童装"}).json()[
                            "data"
                        ]
                        self.assertFalse(
                            client.post(prefix, json={"name": "童装"}).json()["success"]
                        )
                        renamed = client.put(
                            f"{prefix}/{created['id']}", json={"name": "儿童服装"}
                        ).json()["data"]
                        self.assertEqual(renamed["name"], "儿童服装")
                        result = client.post(
                            prefix + "/assign",
                            json={
                                "conv_uid": "existing-0",
                                "category_id": created["id"],
                            },
                        ).json()
                        self.assertTrue(result["success"])
                        assigned = next(
                            c
                            for c in client.get(prefix + "/tree").json()["data"][
                                "conversations"
                            ]
                            if c["conv_uid"] == "existing-0"
                        )
                        self.assertEqual(assigned["category_id"], created["id"])
                        self.assertFalse(
                            client.post(
                                prefix + "/assign",
                                json={
                                    "conv_uid": "other",
                                    "category_id": created["id"],
                                },
                            ).json()["success"]
                        )
                        self.assertTrue(
                            client.post(
                                prefix + "/assign",
                                json={"conv_uid": "existing-0", "category_id": None},
                            ).json()["success"]
                        )
                        self.assertEqual(
                            next(
                                c
                                for c in dao.get_tree().conversations
                                if c.conv_uid == "existing-0"
                            ).category_id,
                            default_id,
                        )
                        dao.assign_category("existing-2", default_id)
                        self.assertTrue(
                            client.delete(f"{prefix}/{default_id}").json()["success"]
                        )
                        tree_after_delete = client.get(prefix + "/tree").json()["data"]
                        self.assertIsNone(tree_after_delete["default_category_id"])
                        self.assertNotIn(
                            default_id,
                            [c["id"] for c in tree_after_delete["categories"]],
                        )
                        self.assertEqual(len(tree_after_delete["conversations"]), 15)
                        self.assertTrue(
                            all(
                                c["category_id"] is None
                                for c in tree_after_delete["conversations"]
                            )
                        )
                        self.assertIsNone(dao.get_tree().default_category_id)

                second = dao.create_category("男装")
                self.assertTrue(dao.conversation_exists("existing-1"))
                dao.assign_category("existing-1", created["id"])
                dao.assign_category("existing-1", second.id, overwrite=False)
                self.assertEqual(
                    next(
                        c
                        for c in dao.get_tree().conversations
                        if c.conv_uid == "existing-1"
                    ).category_id,
                    created["id"],
                )
                dao.assign_category("existing-1", second.id)
                dao.remove_assignment("existing-1")
                self.assertIsNone(
                    next(
                        c
                        for c in dao.get_tree().conversations
                        if c.conv_uid == "existing-1"
                    ).category_id
                )
            finally:
                manager.engine.dispose()

    def test_empty_default_folder_can_be_deleted_without_recreating_it(self):
        with tempfile.TemporaryDirectory() as dirname:
            manager = DatabaseManager()
            manager.init_db("sqlite:///" + (Path(dirname) / "metadata.db").as_posix())
            try:
                Model.metadata.create_all(
                    manager.engine,
                    tables=[
                        ChatHistoryEntity.__table__,
                        ConversationCategoryEntity.__table__,
                        ConversationCategoryMemberEntity.__table__,
                        ConversationCategorySettingsEntity.__table__,
                    ],
                )
                dao = ConversationCategoryDao(manager)
                default = dao.get_tree().default_category_id
                self.assertIsNotNone(default)
                dao.delete_category(default)
                for _ in range(2):
                    tree = dao.get_tree()
                    self.assertIsNone(tree.default_category_id)
                    self.assertEqual(tree.categories, [])
                    self.assertEqual(tree.conversations, [])
            finally:
                manager.engine.dispose()
