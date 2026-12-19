package com.momentum.app.widget

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.double
import org.junit.Assert.assertEquals
import org.junit.Test

/** The to-do widget's rules = the page's (server/shipped_extensions/todo/index.html TodoLogic), both against the same
 *  vector (web/tests/unit/todo-vector.json, copied to the test resources). */
class TodoLogicTest {
    private val v = Json.parseToJsonElement(javaClass.classLoader!!.getResource("todo-vector.json")!!.readText()).jsonObject

    @Test
    fun theVector() {
        for (c in v["cases"]!!.jsonArray.map { it.jsonObject }) {
            val today = c["today"]!!.jsonPrimitive.content
            val tasks = c["tasks"]!!.jsonArray.map { t -> TodoLogic.task(t.jsonObject["id"]!!.jsonPrimitive.content, t.jsonObject) }
            val days = c["days"]!!.jsonObject.mapValues { (_, d) -> TodoLogic.day(d.jsonObject) }
            assertEquals(today, c["open"]!!.jsonArray.map { it.jsonPrimitive.content }, tasks.filter { TodoLogic.isOpen(it, days, today) }.map { it.id })
            for ((id, n) in c["clicks"]!!.jsonObject) assertEquals("$today $id", n.jsonPrimitive.int, TodoLogic.clicks(tasks.first { it.id == id }, days, today))
            for ((id, next) in c["next"]!!.jsonObject) {
                assertEquals("$today $id", if (next is JsonNull) null else next.jsonPrimitive.contentOrNull, TodoLogic.nextDue(tasks.first { it.id == id }, today))
            }
            assertEquals(today, c["doneToday"]!!.jsonArray.map { it.jsonPrimitive.content }, TodoLogic.doneToday(days, today))
        }
    }

    @Test
    fun whatTheTapsBring() {
        val rules = v["rules"]!!.jsonObject.entries.associate { (id, r) ->
            id.toInt() to (r.jsonObject["kind"]!!.jsonPrimitive.content to r.jsonObject["value"]!!.jsonPrimitive.double)
        }
        for (g in v["gain"]!!.jsonArray.map { it.jsonObject }) {
            val task = TodoLogic.task("x", JsonObject(listOfNotNull("taps" to g["taps"]!!, g["momentum"]?.let { "momentum" to it }).toMap()))
            assertEquals(g.toString(), g["gain"]!!.jsonPrimitive.int, TodoLogic.gainOf(task, rules))
        }
    }

    @Test
    fun brokenDocumentsDontCrash() {
        val t = TodoLogic.task("x", JsonObject(emptyMap()))
        assertEquals("days", t.type)
        assertEquals(emptyMap<String, TodoLogic.Entry>(), TodoLogic.day(null))
        assertEquals(false, TodoLogic.isOpen(TodoLogic.task("o", Json.parseToJsonElement("""{"repeat": {"type": "once"}}""").jsonObject), emptyMap(), "2026-12-16"))
    }

    @Test
    fun orderLikeThePage() {
        fun t(id: String, v: String) = TodoLogic.task(id, Json.parseToJsonElement(v).jsonObject)
        val tasks = listOf(
            t("aaa", """{"repeat": {"type": "once", "date": "2026-12-01"}, "created": "2026-12-01T08:00:00Z"}"""),
            t("bbb", """{"repeat": {"type": "days", "every": 1}, "created": "2026-12-03T08:00:00Z"}"""),
            t("ccc", """{"repeat": {"type": "days", "every": 1}}"""),
            t("ddd", """{"repeat": {"type": "weekdays", "days": [1]}, "created": "2026-12-02T08:00:00Z"}"""),
        )
        assertEquals(listOf("ccc", "ddd", "bbb", "aaa"), TodoLogic.ordered(tasks).map { it.id })
    }
}
