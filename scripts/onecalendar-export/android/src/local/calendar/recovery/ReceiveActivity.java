package local.calendar.recovery;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.widget.Toast;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

public final class ReceiveActivity extends Activity {
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        try {
            Uri uri = getIntent().getParcelableExtra(Intent.EXTRA_STREAM);
            if (uri == null && getIntent().getClipData() != null) {
                uri = getIntent().getClipData().getItemAt(0).getUri();
            }
            if (uri == null) throw new IllegalArgumentException("No calendar file received");
            ByteArrayOutputStream bytes = new ByteArrayOutputStream();
            try (InputStream input = getContentResolver().openInputStream(uri)) {
                if (input == null) throw new IllegalArgumentException("Cannot open calendar file");
                byte[] buffer = new byte[8192];
                int count;
                while ((count = input.read(buffer)) != -1) {
                    if (bytes.size() + count > 10_000_000) throw new IllegalArgumentException("File is too large");
                    bytes.write(buffer, 0, count);
                }
            }
            byte[] data = bytes.toByteArray();
            if (!new String(data, StandardCharsets.UTF_8).contains("BEGIN:VCALENDAR")) {
                throw new IllegalArgumentException("Shared file is not an iCalendar file");
            }
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(data);
            StringBuilder name = new StringBuilder();
            for (byte value : digest) name.append(String.format("%02x", value & 0xff));
            File directory = getExternalFilesDir(null);
            if (directory == null) throw new IllegalStateException("Storage unavailable");
            try (FileOutputStream output = new FileOutputStream(new File(directory, name + ".ics"))) {
                output.write(data);
            }
            try (FileOutputStream output = new FileOutputStream(new File(directory, "last.txt"))) {
                output.write((name.toString() + "," + System.currentTimeMillis()).getBytes(StandardCharsets.US_ASCII));
            }
            Toast.makeText(this, "Calendar file saved for recovery", Toast.LENGTH_SHORT).show();
        } catch (Exception error) {
            Toast.makeText(this, "Calendar recovery failed: " + error.getMessage(), Toast.LENGTH_LONG).show();
        }
        finish();
    }
}
