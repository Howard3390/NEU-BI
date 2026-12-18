"""Persistent conversation folders without altering existing history tables."""

from datetime import datetime
from typing import Optional

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import load_only

from dbgpt.storage.chat_history.chat_history_db import ChatHistoryEntity
from dbgpt.storage.metadata import BaseDao, Model

from ..api.schemas import (
    CategorizedConversation,
    ConversationCategory,
    ConversationCategoryTree,
)


class ConversationCategoryEntity(Model):
    __tablename__ = "chat_category"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(80), nullable=False, unique=True)
    gmt_created = Column(DateTime, default=datetime.now, nullable=False)


class ConversationCategoryMemberEntity(Model):
    __tablename__ = "chat_category_member"

    conv_uid = Column(
        String(255),
        ForeignKey("chat_history.conv_uid", ondelete="CASCADE"),
        primary_key=True,
    )
    category_id = Column(
        Integer,
        ForeignKey("chat_category.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )


class ConversationCategorySettingsEntity(Model):
    """Remember whether the initial default folder has been created."""

    __tablename__ = "chat_category_settings"

    id = Column(Integer, primary_key=True)
    default_category_id = Column(
        Integer, ForeignKey("chat_category.id", ondelete="SET NULL"), nullable=True
    )


class ConversationCategoryDao(BaseDao):
    """Folder operations on the configured metadata database."""

    @staticmethod
    def _name(name: str) -> str:
        name = name.strip()
        if not name or len(name) > 80:
            raise ValueError("分类名称不能为空，且不能超过80个字符。")
        if name.casefold() in {"未分类", "uncategorized"}:
            raise ValueError("未分类是系统保留的分类名称。")
        return name

    def ensure_default_category(self) -> Optional[int]:
        """Create the default folder once, even if it is later removed or renamed."""
        try:
            with self.session() as session:
                settings = session.get(ConversationCategorySettingsEntity, 1)
                if settings is not None:
                    if (
                        settings.default_category_id is not None
                        and session.get(
                            ConversationCategoryEntity, settings.default_category_id
                        )
                        is None
                    ):
                        settings.default_category_id = None
                    return settings.default_category_id
                category = (
                    session.query(ConversationCategoryEntity)
                    .filter_by(name="默认分类")
                    .first()
                )
                if category is None:
                    category = ConversationCategoryEntity(name="默认分类")
                    session.add(category)
                    session.flush()
                session.add(
                    ConversationCategorySettingsEntity(
                        id=1, default_category_id=category.id
                    )
                )
                return category.id
        except IntegrityError:
            # A concurrent first request may have initialized the same singleton.
            with self.session(commit=False) as session:
                settings = session.get(ConversationCategorySettingsEntity, 1)
                if settings is None:
                    raise
                return settings.default_category_id

    def delete_category(self, category_id: int) -> None:
        """Remove only the folder and its associations; preserve conversations."""
        self.ensure_default_category()
        with self.session() as session:
            category = session.get(ConversationCategoryEntity, category_id)
            if category is None:
                raise ValueError("分类不存在。")
            settings = session.get(ConversationCategorySettingsEntity, 1)
            if settings and settings.default_category_id == category_id:
                settings.default_category_id = None
            session.query(ConversationCategoryMemberEntity).filter_by(
                category_id=category_id
            ).delete(synchronize_session=False)
            session.flush()
            session.delete(category)

    def create_category(self, name: str) -> ConversationCategory:
        name = self._name(name)
        try:
            with self.session() as session:
                category = ConversationCategoryEntity(name=name)
                session.add(category)
                session.flush()
                return ConversationCategory(id=category.id, name=category.name)
        except IntegrityError as error:
            raise ValueError("该分类名称已存在。") from error

    def rename_category(self, category_id: int, name: str) -> ConversationCategory:
        name = self._name(name)
        try:
            with self.session() as session:
                category = session.get(ConversationCategoryEntity, category_id)
                if category is None:
                    raise ValueError("分类不存在。")
                category.name = name
                session.flush()
                return ConversationCategory(id=category.id, name=category.name)
        except IntegrityError as error:
            raise ValueError("该分类名称已存在。") from error

    def category_exists(self, category_id: int) -> bool:
        with self.session(commit=False) as session:
            return session.get(ConversationCategoryEntity, category_id) is not None

    def conversation_exists(self, conv_uid: str) -> bool:
        with self.session(commit=False) as session:
            return (
                session.query(ChatHistoryEntity.id).filter_by(conv_uid=conv_uid).first()
                is not None
            )

    def assign_category(
        self, conv_uid: str, category_id: Optional[int], *, overwrite: bool = True
    ) -> None:
        """Move a saved analysis conversation without changing any messages."""
        with self.session() as session:
            conversation = (
                session.query(ChatHistoryEntity).filter_by(conv_uid=conv_uid).first()
            )
            if conversation is None or conversation.chat_mode != "chat_react_agent":
                raise ValueError("对话不存在。")
            if (
                category_id is not None
                and session.get(ConversationCategoryEntity, category_id) is None
            ):
                raise ValueError("分类不存在。")
            membership = session.get(ConversationCategoryMemberEntity, conv_uid)
            if membership is None:
                if category_id is not None:
                    session.add(
                        ConversationCategoryMemberEntity(
                            conv_uid=conv_uid, category_id=category_id
                        )
                    )
            elif overwrite:
                if category_id is None:
                    session.delete(membership)
                else:
                    membership.category_id = category_id

    def remove_assignment(self, conv_uid: str) -> None:
        with self.session() as session:
            membership = session.get(ConversationCategoryMemberEntity, conv_uid)
            if membership is not None:
                session.delete(membership)

    def get_tree(self) -> ConversationCategoryTree:
        """List all folder summaries without fetching full report/message contents."""
        default_category_id = self.ensure_default_category()

        def format_date(value):
            return value.strftime("%Y-%m-%d %H:%M:%S") if value else None

        with self.session(commit=False) as session:
            categories = (
                session.query(ConversationCategoryEntity)
                .order_by(ConversationCategoryEntity.id)
                .all()
            )
            rows = (
                session.query(
                    ChatHistoryEntity, ConversationCategoryMemberEntity.category_id
                )
                .outerjoin(
                    ConversationCategoryMemberEntity,
                    ChatHistoryEntity.conv_uid
                    == ConversationCategoryMemberEntity.conv_uid,
                )
                .filter(ChatHistoryEntity.chat_mode == "chat_react_agent")
                .options(
                    load_only(
                        ChatHistoryEntity.conv_uid,
                        ChatHistoryEntity.chat_mode,
                        ChatHistoryEntity.summary,
                        ChatHistoryEntity.app_code,
                        ChatHistoryEntity.user_name,
                        ChatHistoryEntity.sys_code,
                        ChatHistoryEntity.gmt_created,
                        ChatHistoryEntity.gmt_modified,
                    )
                )
                .order_by(
                    ChatHistoryEntity.gmt_created.desc(), ChatHistoryEntity.id.desc()
                )
                .all()
            )
            return ConversationCategoryTree(
                categories=[
                    ConversationCategory(id=c.id, name=c.name) for c in categories
                ],
                default_category_id=default_category_id,
                conversations=[
                    CategorizedConversation(
                        conv_uid=c.conv_uid,
                        user_input=c.summary,
                        chat_mode=c.chat_mode,
                        app_code=c.app_code,
                        user_name=c.user_name,
                        sys_code=c.sys_code,
                        gmt_created=format_date(c.gmt_created),
                        gmt_modified=format_date(c.gmt_modified),
                        category_id=category_id
                        if category_id is not None
                        else default_category_id,
                    )
                    for c, category_id in rows
                ],
            )
