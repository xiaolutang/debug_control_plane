package com.pantas.debug.controlplane.flutter
import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.atomic.AtomicInteger

class CallerIsolationTest {
    @Test fun `different engine cannot release or retry another engine active and completed lease`() = runBlocking {
        val calls=AtomicInteger();val owner=SharedStartup { object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop():SharedStartup.CloseOutcome {calls.incrementAndGet();return SharedStartup.CloseOutcome.SUCCESS}
        } }
        val a=owner.attach();val b=owner.attach();val al=owner.start(a,"config","a");val bl=owner.start(b,"config","b")
        assertEquals(SharedStartup.StopResult.STALE,owner.releaseAs(b,al,100));assertEquals(0,calls.get())
        assertEquals(SharedStartup.StopResult.STALE,owner.retryCloseAs(b,al,100));assertEquals(0,calls.get())
        assertEquals(SharedStartup.StopResult.STILL_IN_USE,owner.releaseAs(a,al,500))
        assertEquals(SharedStartup.StopResult.STALE,owner.releaseAs(b,al,100))
        assertEquals(SharedStartup.StopResult.STALE,owner.retryCloseAs(b,al,100))
        assertEquals(SharedStartup.StopResult.STOPPED,owner.releaseAs(b,bl,500));assertEquals(1,calls.get())
    }
    @Test fun `different engine cannot join a pending close or trigger retry`() = runBlocking {
        val calls=AtomicInteger();val entered=CompletableDeferred<Unit>();val finish=CompletableDeferred<Unit>()
        val owner=SharedStartup { object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop():SharedStartup.CloseOutcome {calls.incrementAndGet();entered.complete(Unit);finish.await();return SharedStartup.CloseOutcome.SUCCESS}
        } }
        val a=owner.attach();val b=owner.attach();val lease=owner.start(a,"config","a")
        val closing=async {owner.releaseAs(a,lease,1000)}
        try {
            withTimeout(500) { entered.await() }
            assertEquals(SharedStartup.StopResult.STALE,withTimeout(200){owner.releaseAs(b,lease,50)})
            assertEquals(SharedStartup.StopResult.STALE,withTimeout(200){owner.retryCloseAs(b,lease,50)})
            assertEquals(1,calls.get())
        } finally {finish.complete(Unit)}
        assertEquals(SharedStartup.StopResult.STOPPED,closing.await())
        assertEquals(SharedStartup.StopResult.STALE,owner.releaseAs(b,lease,50))
        assertEquals(SharedStartup.StopResult.STOPPED,owner.releaseAs(a,lease,50))
    }
    @Test fun `different engine cannot retry a confirmed retryable close`() = runBlocking {
        val calls=AtomicInteger();val owner=SharedStartup { object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop():SharedStartup.CloseOutcome = if(calls.incrementAndGet()==1) SharedStartup.CloseOutcome.RETRYABLE else SharedStartup.CloseOutcome.SUCCESS
        } }
        val a=owner.attach();val b=owner.attach();val lease=owner.start(a,"cfg","op")
        assertEquals(SharedStartup.StopResult.PENDING,owner.releaseAs(a,lease,500))
        assertEquals(SharedStartup.StopResult.STALE,owner.retryCloseAs(b,lease,100));assertEquals(1,calls.get())
        assertEquals(SharedStartup.StopResult.STOPPED,owner.retryCloseAs(a,lease,500));assertEquals(2,calls.get())
    }
    @Test fun `retired actor cannot read completed lease result as if still attached`() = runBlocking {
        val owner=SharedStartup { object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop()=SharedStartup.CloseOutcome.SUCCESS
        } }
        val old=owner.attach();val lease=owner.start(old,"cfg","op")
        assertEquals(SharedStartup.StopResult.STOPPED,owner.releaseAs(old,lease,500))
        assertTrue(owner.detach(old))
        val current=owner.attach()
        assertEquals(SharedStartup.StopResult.STALE,owner.releaseAs(old,lease,50))
        assertEquals(SharedStartup.StopResult.STALE,owner.retryCloseAs(old,lease,50))
        assertEquals(SharedStartup.StopResult.STALE,owner.releaseAs(current,lease,50))
    }
    @Test fun `public release APIs require an independent caller`() {
        val raw=SharedStartup::class.java.declaredMethods.filter {
            it.name in listOf("release","retryClose") && java.lang.reflect.Modifier.isPublic(it.modifiers)
        }
        assertTrue("actorless close entrypoint must not be public",raw.isEmpty())
    }

}
