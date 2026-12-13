package com.dcn.mobile;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothSocket;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.TextUtils;
import android.util.Log;
import android.widget.Button;
import android.widget.EditText;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.IOException;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.UUID;

/**
 * DCN Mobile client.
 *
 * Connects to the Windows laptop over Bluetooth Classic SPP and sends
 * newline-delimited JSON packets that are consumed by app/bluetooth_bridge.py
 * on the laptop, which forwards them to the FastAPI ingress endpoint.
 */
public class MainActivity extends Activity {

    private static final String TAG = "DCN_Mobile";

    /** Standard SPP (Serial Port Profile) UUID. */
    private static final UUID SPP_UUID =
            UUID.fromString("00001101-0000-1000-8000-00805F9B34FB");

    private static final int REQUEST_ENABLE_BT = 1001;
    private static final int REQUEST_BT_PERMISSIONS = 1002;
    private static final long SOS_COOLDOWN_MS = 5000L;

    private final Handler mainHandler = new Handler(Looper.getMainLooper());

    private BluetoothAdapter bluetoothAdapter;
    private BluetoothSocket socket;
    private boolean connecting = false;

    private TextView statusText;
    private TextView resultText;
    private Button connectBtn;
    private Button sosBtn;
    private Button sendBtn;
    private EditText messageInput;

    private long lastSosMs = 0L;
    private String senderId;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        statusText = findViewById(R.id.status_text);
        resultText = findViewById(R.id.result_text);
        connectBtn = findViewById(R.id.connect_btn);
        sosBtn = findViewById(R.id.sos_btn);
        sendBtn = findViewById(R.id.send_btn);
        messageInput = findViewById(R.id.message_input);

        SharedPreferences prefs = getSharedPreferences("dcn", MODE_PRIVATE);
        senderId = prefs.getString("sender_id", null);
        if (TextUtils.isEmpty(senderId)) {
            senderId = "DCN_" + Long.toHexString(System.currentTimeMillis() % 1000000L).toUpperCase();
            prefs.edit().putString("sender_id", senderId).apply();
        }

        bluetoothAdapter = BluetoothAdapter.getDefaultAdapter();
        if (bluetoothAdapter == null) {
            statusText.setText("Bluetooth is not supported on this device.");
            connectBtn.setEnabled(false);
            sosBtn.setEnabled(false);
            sendBtn.setEnabled(false);
            return;
        }

        connectBtn.setOnClickListener(v -> ensureBluetoothReady());
        sosBtn.setOnClickListener(v -> sendSos());
        sendBtn.setOnClickListener(v -> sendNormalMessage());

        setConnectionState(false, "Disconnected");
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        closeSocket();
    }

    // ---- Bluetooth enable / permissions ----

    private void ensureBluetoothReady() {
        if (!bluetoothAdapter.isEnabled()) {
            Intent enableIntent = new Intent(BluetoothAdapter.ACTION_REQUEST_ENABLE);
            startActivityForResult(enableIntent, REQUEST_ENABLE_BT);
            return;
        }
        if (hasBluetoothConnectPermission()) {
            showDevicePicker();
        } else {
            requestBluetoothPermissions();
        }
    }

    private boolean hasBluetoothConnectPermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            return checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT)
                    == PackageManager.PERMISSION_GRANTED;
        }
        return true;
    }

    private void requestBluetoothPermissions() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            requestPermissions(
                    new String[]{
                            Manifest.permission.BLUETOOTH_CONNECT,
                            Manifest.permission.BLUETOOTH_SCAN
                    },
                    REQUEST_BT_PERMISSIONS);
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQUEST_ENABLE_BT) {
            if (resultCode == RESULT_OK) {
                ensureBluetoothReady();
            } else {
                Toast.makeText(this, "Bluetooth must be enabled to send messages.",
                        Toast.LENGTH_SHORT).show();
            }
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQUEST_BT_PERMISSIONS) {
            boolean granted = grantResults.length > 0
                    && grantResults[0] == PackageManager.PERMISSION_GRANTED;
            if (granted) {
                showDevicePicker();
            } else {
                Toast.makeText(this, "Bluetooth permission is required to connect.",
                        Toast.LENGTH_SHORT).show();
            }
        }
    }

    // ---- Device selection & connection ----

    @SuppressLint("MissingPermission")
    private void showDevicePicker() {
        Set<BluetoothDevice> bonded = bluetoothAdapter.getBondedDevices();
        if (bonded == null || bonded.isEmpty()) {
            new AlertDialog.Builder(this)
                    .setTitle("No paired devices")
                    .setMessage("Pair your laptop in Android Bluetooth settings first, then tap Connect again.")
                    .setPositiveButton("OK", null)
                    .show();
            return;
        }
        final List<BluetoothDevice> devices = new ArrayList<>(bonded);
        String[] names = new String[devices.size()];
        for (int i = 0; i < devices.size(); i++) {
            names[i] = devices.get(i).getName() + "\n" + devices.get(i).getAddress();
        }
        new AlertDialog.Builder(this)
                .setTitle("Select your laptop")
                .setItems(names, (dialog, which) -> connectToDevice(devices.get(which)))
                .show();
    }

    @SuppressLint("MissingPermission")
    private void connectToDevice(BluetoothDevice device) {
        if (connecting) {
            return;
        }
        connecting = true;
        setConnectionState(false, "Connecting to " + device.getName() + "…");
        closeSocket();

        Log.d(TAG, "connectToDevice: selected paired device = " + device.getName()
                + " [" + device.getAddress() + "]");

        new Thread(() -> {
            BluetoothSocket firstSocket = null;
            try {
                Log.d(TAG, "connectToDevice: [1/2] creating RFCOMM socket via SPP UUID " + SPP_UUID);
                firstSocket = device.createRfcommSocketToServiceRecord(SPP_UUID);
                bluetoothAdapter.cancelDiscovery();
                Log.d(TAG, "connectToDevice: [1/2] socket created, calling connect()…");
                firstSocket.connect();
                socket = firstSocket;
                Log.d(TAG, "connectToDevice: [1/2] connect() SUCCESS for " + device.getName() + " (via SPP UUID)");
                mainHandler.post(() ->
                        setConnectionState(true, "Connected to " + device.getName()));
            } catch (IOException e) {
                Log.e(TAG, "connectToDevice: [1/2] connect() via SPP UUID FAILED for "
                        + device.getName() + " [" + device.getAddress() + "]", e);
                closeSocketQuietly(firstSocket);
                Log.d(TAG, "connectToDevice: [2/2] fallback: creating RFCOMM socket on channel 1…");
                try {
                    BluetoothSocket fallback = (BluetoothSocket) device.getClass()
                            .getMethod("createRfcommSocket", int.class)
                            .invoke(device, 1);
                    bluetoothAdapter.cancelDiscovery();
                    Log.d(TAG, "connectToDevice: [2/2] fallback socket created, calling connect()…");
                    fallback.connect();
                    socket = fallback;
                    Log.d(TAG, "connectToDevice: [2/2] connect() SUCCESS for " + device.getName() + " (channel 1 fallback)");
                    mainHandler.post(() ->
                            setConnectionState(true, "Connected to " + device.getName()));
                } catch (Exception fallbackEx) {
                    Log.e(TAG, "connectToDevice: [2/2] fallback connect() on channel 1 FAILED for "
                            + device.getName() + " [" + device.getAddress() + "]", fallbackEx);
                    mainHandler.post(() -> {
                        setConnectionState(false, "Connection failed: " + fallbackEx.getMessage());
                        Toast.makeText(this,
                                "Could not connect. Make sure the laptop Bluetooth bridge is running.",
                                Toast.LENGTH_LONG).show();
                    });
                }
            } finally {
                connecting = false;
            }
        }, "DCN-BT-Connect").start();
    }

    private void closeSocket() {
        if (socket != null) {
            try {
                socket.close();
            } catch (IOException ignored) {
            }
            socket = null;
        }
    }

    private void setConnectionState(boolean connected, String status) {
        statusText.setText(status);
        connectBtn.setEnabled(!connecting);
        sosBtn.setEnabled(connected);
        sendBtn.setEnabled(connected);
        messageInput.setEnabled(connected);
    }

    // ---- Sending ----

    private void sendSos() {
        long now = System.currentTimeMillis();
        if (now - lastSosMs < SOS_COOLDOWN_MS) {
            resultText.setText("Please wait a moment before sending another SOS.");
            return;
        }
        lastSosMs = now;
        sendPacket("SOS - Emergency assistance needed immediately", true);
    }

    private void sendNormalMessage() {
        String text = messageInput.getText().toString().trim();
        if (TextUtils.isEmpty(text)) {
            resultText.setText("Please type a message first.");
            return;
        }
        sendPacket(text, false);
    }

    private void sendPacket(String message, boolean isSos) {
        if (socket == null || !socket.isConnected()) {
            resultText.setText("Not connected. Tap Connect first.");
            setConnectionState(false, "Disconnected");
            return;
        }
        new Thread(() -> {
            try {
                JSONObject obj = new JSONObject();
                obj.put("sender_id", senderId);
                obj.put("message", message);
                obj.put("is_sos_button", isSos);
                String line = obj.toString() + "\n";
                OutputStream out = socket.getOutputStream();
                out.write(line.getBytes(StandardCharsets.UTF_8));
                out.flush();
                Log.d(TAG, "sendPacket: wrote " + line.length()
                        + " bytes to socket successfully (isSos=" + isSos + ")");
                mainHandler.post(() ->
                        resultText.setText((isSos ? "SOS" : "Message") + " sent successfully."));
                if (!isSos) {
                    mainHandler.post(() -> messageInput.setText(""));
                }
            } catch (Exception e) {
                Log.e(TAG, "sendPacket: write failed for message='" + message
                        + "' isSos=" + isSos, e);
                mainHandler.post(() -> {
                    resultText.setText("Send failed: " + e.getMessage());
                    closeSocket();
                    setConnectionState(false, "Disconnected");
                });
            }
        }, "DCN-BT-Send").start();
    }
}
