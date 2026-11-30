package com.pantas.debug.controlplane.flutter

import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

class DetachedRecoveryTest {
    @Test fun `lost detach response can be recovered until terminal then explicitly acknowledged`() = runBlocking {
        val host=SharedStartup.HostAuthority();val entered=CountDownLatch(1);val finish=CountDownLatch(1);val calls=AtomicInteger()
        val owner=SharedStartup({entered.countDown();check(finish.await(3,TimeUnit.SECONDS));object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop():SharedStartup.CloseOutcome = if(calls.incrementAndGet()==1) SharedStartup.CloseOutcome.RETRYABLE else SharedStartup.CloseOutcome.SUCCESS
        }},host)
        val engine=owner.attach();val other=owner.attach();val attempt=async(Dispatchers.Default){try{owner.start(engine,"cfg","op");null}catch(e:IllegalStateException){e}}
        try {
            assertTrue(withContext(Dispatchers.IO){entered.await(1,TimeUnit.SECONDS)})
            val forgotten=checkNotNull(owner.detachPending(engine))
            assertFalse(owner.acknowledgeDetached(host,engine,"op"))
            assertNull(owner.resolveForHost(SharedStartup.HostAuthority(),engine,"op"))
            assertNull(owner.resolveForHost(host,other,"op"))
            try{owner.resolveOrAbort(engine,"op");fail("old channel must be rejected")}catch(_:IllegalStateException){}
            val state=owner.resolveForHost(host,engine,"op") as SharedStartup.Resolution.PendingCleanup
            assertSame(forgotten,state.token)
            finish.countDown();assertNotNull(withTimeout(1000){attempt.await()})
            val stopped=withTimeout(1000){while(true){val result=owner.retryCleanupFromHost(host,state.token,100);if(result==SharedStartup.StopResult.STOPPED)return@withTimeout result;delay(5)};error("unreachable")}
            assertEquals(SharedStartup.StopResult.STOPPED,stopped);assertEquals(2,calls.get())
            assertEquals(SharedStartup.Resolution.Stopped,owner.resolveForHost(host,engine,"op"))
            assertFalse(owner.acknowledgeDetached(SharedStartup.HostAuthority(),engine,"op"))
            assertTrue(owner.acknowledgeDetached(host,engine,"op"));assertNull(owner.resolveForHost(host,engine,"op"))
        } finally {finish.countDown()}
    }
    @Test fun `detached operation can be retired when surviving engine adopts resource`() = runBlocking {
        val host=SharedStartup.HostAuthority();val entered=CountDownLatch(1);val finish=CountDownLatch(1);val stops=AtomicInteger()
        val owner=SharedStartup({entered.countDown();check(finish.await(3,TimeUnit.SECONDS));object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop():SharedStartup.CloseOutcome {stops.incrementAndGet();return SharedStartup.CloseOutcome.SUCCESS}
        }},host)
        val a=owner.attach();val b=owner.attach();val first=async(Dispatchers.Default){try{owner.start(a,"cfg","a");null}catch(e:IllegalStateException){e}}
        try {
            assertTrue(withContext(Dispatchers.IO){entered.await(1,TimeUnit.SECONDS)})
            val survivor=async(start=CoroutineStart.UNDISPATCHED){owner.start(b,"cfg","b")}
            val oldToken=checkNotNull(owner.detachPending(a));finish.countDown();assertNotNull(first.await());val lease=survivor.await()
            assertEquals(SharedStartup.StopResult.STALE,owner.retryCleanupFromHost(host,oldToken,50))
            assertEquals(SharedStartup.Resolution.Aborted,owner.resolveForHost(host,a,"a"))
            assertTrue(owner.acknowledgeDetached(host,a,"a"));assertNull(owner.resolveForHost(host,a,"a"));assertEquals(0,stops.get())
            assertEquals(SharedStartup.StopResult.STOPPED,owner.releaseAs(b,lease,500));assertEquals(1,stops.get())
        } finally {finish.countDown()}
    }
    @Test fun `unknown factory ownership after lost detach remains recoverable and cannot be acknowledged`() = runBlocking {
        val host=SharedStartup.HostAuthority();val entered=CountDownLatch(1);val finish=CountDownLatch(1);val failed=CompletableDeferred<Unit>()
        val owner=SharedStartup({entered.countDown();check(finish.await(3,TimeUnit.SECONDS));failed.complete(Unit);throw AssertionError("unknown allocation")},host)
        val engine=owner.attach();val attempt=async(Dispatchers.Default){try{owner.start(engine,"cfg","op");null}catch(e:IllegalStateException){e}}
        try {
            assertTrue(withContext(Dispatchers.IO){entered.await(1,TimeUnit.SECONDS)})
            val token=checkNotNull(owner.detachPending(engine));finish.countDown();assertNotNull(attempt.await());withTimeout(1000){failed.await()}
            val other=owner.attach()
            withTimeout(1000){while(true){
                try {owner.start(other,"other","probe",50);fail("unknown allocation must block")}
                catch(e:IllegalArgumentException){assertEquals("hub_config_conflict",e.message)}
                catch(e:IllegalStateException){if(e.message=="factory_ownership_unknown")break else throw e}
                delay(5)
            }}
            assertSame(token,(owner.resolveForHost(host,engine,"op") as SharedStartup.Resolution.PendingCleanup).token)
            assertEquals(SharedStartup.StopResult.PENDING,owner.retryCleanupFromHost(host,token,50))
            assertFalse(owner.acknowledgeDetached(host,engine,"op"))
        } finally {finish.countDown()}
    }
    @Test fun `shared pending cleanup acknowledgements do not erase another engine record`() = runBlocking {
        val host=SharedStartup.HostAuthority();val entered=CountDownLatch(1);val finish=CountDownLatch(1)
        val owner=SharedStartup({entered.countDown();check(finish.await(3,TimeUnit.SECONDS));object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop()=SharedStartup.CloseOutcome.SUCCESS
        }},host)
        val a=owner.attach();val b=owner.attach();val first=async(Dispatchers.Default){try{owner.start(a,"cfg","a");null}catch(e:IllegalStateException){e}}
        try {
            assertTrue(withContext(Dispatchers.IO){entered.await(1,TimeUnit.SECONDS)})
            val second=async(start=CoroutineStart.UNDISPATCHED){try{owner.start(b,"cfg","b");null}catch(e:IllegalStateException){e}}
            val one=checkNotNull(owner.detachPending(a));val two=checkNotNull(owner.detachPending(b));assertSame(one,two)
            finish.countDown();assertNotNull(first.await());assertNotNull(second.await())
            withTimeout(1000){while(owner.retryCleanupFromHost(host,one,50)!=SharedStartup.StopResult.STOPPED)delay(5)}
            assertTrue(owner.acknowledgeDetached(host,a,"a"));assertNull(owner.resolveForHost(host,a,"a"))
            assertEquals(SharedStartup.Resolution.Stopped,owner.resolveForHost(host,b,"b"));assertTrue(owner.acknowledgeDetached(host,b,"b"))
        } finally {finish.countDown()}
    }

}
