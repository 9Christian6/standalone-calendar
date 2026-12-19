package local.calendar.fast;

import android.util.Base64;
import com.android.uiautomator.core.Configurator;
import com.android.uiautomator.testrunner.UiAutomatorTestCase;
import java.io.BufferedReader;
import java.io.File;
import java.io.InputStreamReader;
import java.nio.file.Files;

/** A short-lived, adb-only UI hierarchy reader; it requests no app permissions. */
public class FastAgent extends UiAutomatorTestCase {
    public void testRun() throws Exception {
        String name = getParams().getString("snapshot");
        if (name == null || !name.matches("calendar-fast-[a-f0-9]+\\.xml")) {
            throw new IllegalArgumentException("Invalid temporary snapshot name");
        }
        File file = new File("/data/local/tmp/local/tmp", name);
        // Avoid hammering OneCalendar while it is rebuilding the week view.
        Configurator.getInstance().setWaitForIdleTimeout(300);
        BufferedReader reader = new BufferedReader(new InputStreamReader(System.in));
        System.out.println("FAST_AGENT_READY");
        System.out.flush();
        try {
            String line;
            while ((line = reader.readLine()) != null) {
                if (line.equals("quit")) break;
                if (!line.equals("dump")) continue;
                try {
                    if (file.exists() && !file.delete()) throw new IllegalStateException("Cannot remove old snapshot");
                    long deadline = System.currentTimeMillis() + 8000;
                    while (!file.exists() && System.currentTimeMillis() < deadline) {
                        getUiDevice().dumpWindowHierarchy(name);
                        if (!file.exists()) Thread.sleep(300);
                    }
                    byte[] bytes = Files.readAllBytes(file.toPath());
                    System.out.println("FAST_AGENT_XML:" + Base64.encodeToString(bytes, Base64.NO_WRAP));
                } catch (Exception error) {
                    System.out.println("FAST_AGENT_ERROR:" + error.toString());
                } finally {
                    file.delete();
                    System.out.flush();
                }
            }
        } finally {
            file.delete();
        }
    }
}
