package web.app.jenkins

import groovy.json.JsonOutput
import hudson.ExtensionList
import hudson.security.AbstractPasswordBasedSecurityRealm
import jakarta.servlet.http.HttpServletRequest
import jakarta.servlet.http.HttpServletResponse
import java.util.logging.Level
import java.util.logging.Logger
import jenkins.model.Jenkins
import jenkins.security.BasicHeaderAuthenticator
import jenkins.security.SecurityListener
import org.springframework.security.core.Authentication

class SignInLine {
    static final int LONGEST_ACCOUNT = 200
    static final String BLANKS = /[\s\p{Z}\p{Cc}]+/

    static void write(String result, String account) {
        def request = Thread.currentThread().name =~ /^Handling .* from (\S+) : /
        def address = request.find() ? request.group(1) : '-'
        def shown = JsonOutput.toJson(account.replaceAll(BLANKS, ' ').strip().take(LONGEST_ACCOUNT))
        Logger.getLogger('infinito').logp(
            Level.INFO, 'sign-in', result, "account=${shown} address=${address}".toString()
        )
    }
}

class SignInListener extends SecurityListener {
    @Override
    protected void failedToAuthenticate(String username) {
        SignInLine.write('refused', username)
    }

    @Override
    protected void loggedIn(String username) {
        SignInLine.write('accepted', username)
    }

    @Override
    protected void userCreated(String username) {
        SignInLine.write('created', username)
    }
}

class RefusedBasicHeader extends BasicHeaderAuthenticator {
    @Override
    Authentication authenticate2(
        HttpServletRequest request, HttpServletResponse response, String username, String password
    ) {
        if (!(Jenkins.get().securityRealm instanceof AbstractPasswordBasedSecurityRealm)) {
            SignInLine.write('refused', username)
        }
        return null
    }
}

ExtensionList.lookup(SecurityListener).add(new SignInListener())
def authenticators = ExtensionList.lookup(BasicHeaderAuthenticator)
def askedLast = new RefusedBasicHeader()
authenticators.add(askedLast)
if (!authenticators.last().is(askedLast)) {
    authenticators.remove(askedLast)
    throw new IllegalStateException('Jenkins sorts authenticators by class name and must ask RefusedBasicHeader last')
}
