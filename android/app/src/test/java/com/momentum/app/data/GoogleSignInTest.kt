package com.momentum.app.data

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Sign in with Google: the token's credential types the app takes (data/GoogleSignIn.kt). */
class GoogleSignInTest {
    @Test
    fun acceptsTheSignInWithGoogleFlowsToken() {
        // GetSignInWithGoogleOption answers with this type; rejecting it lost every Play user's token
        assertTrue("com.google.android.libraries.identity.googleid.TYPE_GOOGLE_ID_TOKEN_SIWG_CREDENTIAL" in GoogleSignIn.TOKEN_TYPES)
        assertTrue("com.google.android.libraries.identity.googleid.TYPE_GOOGLE_ID_TOKEN_CREDENTIAL" in GoogleSignIn.TOKEN_TYPES)
    }

    @Test
    fun googlesRefusalsDressedAsCancelsAreShown() {
        assertTrue(GoogleSignIn.googleRefusal("[16] Account reauth failed."))
        assertFalse(GoogleSignIn.googleRefusal("activity is cancelled by the user."))
        assertFalse(GoogleSignIn.googleRefusal(null))
    }
}
