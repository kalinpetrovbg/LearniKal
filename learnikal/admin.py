"""Explicit administrative operations; no generic API proxy or client-side secrets."""
import psycopg
from fastapi import HTTPException
from pydantic import ValidationError

from . import models as m
from .accounts import Accounts
from .postgres import StorageError
from .recovery import EMAIL

# Each resource has a fixed table, projection, search expression and validated models.
CATALOG = {
    "topics": ("topics","id,slug,name,is_active","name || ' ' || slug",m.TopicInput,m.TopicUpdate),
    "subtopics": ("subtopics","id,topic_id,slug,name,is_active","name || ' ' || slug",m.SubtopicInput,m.SubtopicUpdate),
    "questions": ("questions","id,topic_id,subtopic_id,text,difficulty,is_active","text",m.QuestionInput,m.QuestionUpdate),
    "instructions": ("instructions","id,type,text,position,is_active","text || ' ' || type",m.InstructionInput,m.InstructionUpdate),
}
READ = {k:v[:3] for k,v in CATALOG.items()} | {
    "answers":("answers","id,user_id,topic_id,subtopic_id,question_id,score,difficulty,independence_score,clarity_score,completeness_score,created_at","id::text || ' ' || user_id::text"),
    "subscriptions":("user_topic_subscriptions","user_id,topic_id,created_at","user_id::text || ' ' || topic_id::text"),
}
ACTIONS = {
    "topics":("create_topic","update_topic","delete_topic"),
    "subtopics":("create_subtopic","update_subtopic","delete_subtopic"),
    "questions":("create_question","update_question","delete_question"),
    "instructions":("create_instruction","update_instruction","delete_instruction"),
}


def validate(model,payload):
    if not isinstance(payload,dict) or set(payload)-set(model.model_fields):
        raise HTTPException(400,"Unexpected fields.")
    try:
        # Nullable optional fields are only meaningful in create models; update
        # operations cannot clear required database fields.
        if model in (m.TopicUpdate,m.SubtopicUpdate,m.QuestionUpdate,m.InstructionUpdate,m.UserUpdate) and any(v is None for v in payload.values()):
            raise ValueError()
        return model.model_validate(payload)
    except (ValidationError,ValueError):
        raise HTTPException(400,"Invalid fields. Check required values and ranges.") from None


class Admin:
    def __init__(self,store):
        self.store=store

    def listing(self,actor,resource,offset,search):
        if resource not in READ:
            raise HTTPException(404,"Unknown resource.")
        table,columns,expression=READ[resource]
        order="user_id,topic_id" if resource=="subscriptions" else "id DESC"
        try:
            with self.store._connect() as conn:
                Accounts._admin(conn,actor)
                rows=conn.execute(f"SELECT {columns} FROM {table} WHERE (%s='' OR ({expression}) ILIKE %s) ORDER BY {order} LIMIT 51 OFFSET %s",
                                  (search,"%"+search+"%",offset)).fetchall()
                return {"items":rows[:50],"next_offset":offset+50 if len(rows)>50 else None}
        except psycopg.Error as exc:
            raise StorageError("Administrative listing unavailable") from exc

    def mutate(self,actor,resource,action,payload):
        allowed = {k:{"create","update","delete"} for k in CATALOG} | {
            "users":{"create","update","delete"},"subscriptions":{"create","delete"},"answers":{"create"}}
        if resource not in allowed or action not in allowed[resource] or not isinstance(payload,dict):
            raise HTTPException(400,"Unsupported administrative operation.")
        # Audit records indicate an authorized attempt, not a confirmed successful mutation.
        target=payload.get("id",payload.get("user_id","new"))
        if type(target) is not int:
            target="new"
        try:
            with self.store._connect() as conn:
                Accounts._admin(conn,actor)
                if resource=="users" and type(target) is int and conn.execute(
                    "SELECT 1 FROM web_administrator WHERE user_id=%s",(target,)).fetchone():
                    raise HTTPException(403,"Administrator account cannot be modified here.")
                conn.execute("INSERT INTO web_admin_audit(actor_id,action,target) VALUES (%s,%s,%s)",
                             (actor,resource+":"+action,str(target)))
        except psycopg.Error as exc:
            raise StorageError("Administrative audit unavailable") from exc
        if resource in CATALOG:
            create,update,delete=ACTIONS[resource]
            if action=="create":
                return getattr(self.store,create)(validate(CATALOG[resource][3],payload))
            identifier=self.id_field(payload)
            if action=="update":
                fields={k:v for k,v in payload.items() if k!="id"}
                return getattr(self.store,update)(identifier,validate(CATALOG[resource][4],fields))
            if action=="delete" and set(payload)=={"id","confirm"} and payload["confirm"] is True:
                getattr(self.store,delete)(identifier)
                return {"ok":True}
        if resource=="users":
            if action=="create":
                user=validate(m.UserInput,payload)
                if len(user.password)<12 or not EMAIL.fullmatch(user.email):
                    raise HTTPException(400,"Use a valid email and a password of at least 12 characters.")
                return self.store.create_user(user)
            identifier=self.id_field(payload)
            if action=="update":
                fields={k:v for k,v in payload.items() if k!="id"}
                if "password" in fields:
                    raise HTTPException(400,"Use the verified email password recovery flow.")
                user=validate(m.UserUpdate,fields)
                if user.email and not EMAIL.fullmatch(user.email):
                    raise HTTPException(400,"Enter a valid email.")
                return self.store.update_user(identifier,user)
            if action=="delete" and set(payload)=={"id","confirm"} and payload["confirm"] is True:
                self.store.delete_user(identifier)
                return {"ok":True}
        if resource=="subscriptions" and action in ("create","delete"):
            if set(payload)!=({"user_id","topic_id"} if action=="create" else {"user_id","topic_id","confirm"}):
                raise HTTPException(400,"Unexpected fields.")
            uid=self.id_field(payload,"user_id");tid=self.id_field(payload,"topic_id")
            if action=="create":
                return self.store.subscribe_topic(uid,tid)
            if payload["confirm"] is True:
                self.store.unsubscribe_topic(uid,tid)
                return {"ok":True}
        if resource=="answers" and action=="create":
            if "id" in payload:
                raise HTTPException(400,"Answer IDs are assigned by the server.")
            answer=validate(m.AnswerInput,payload)
            if answer.user_id is None:
                raise HTTPException(400,"Select the learner explicitly.")
            return self.store.create_answer(answer)
        raise HTTPException(400,"Unsupported administrative operation.")

    @staticmethod
    def id_field(payload,key="id"):
        value=payload.get(key)
        if type(value) is not int or not 1<=value<=2147483647:
            raise HTTPException(400,"Invalid ID.")
        return value
