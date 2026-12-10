package app.gesturecontrol.gesture_phone

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import android.content.Intent
import android.provider.Settings
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.EventChannel
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    private val accessibilityChannelName = "gesture_phone/accessibility"
    private val cameraChannelName = "gesture_phone/camera"
    private val cameraFramesChannelName = "gesture_phone/camera_frames"
    private val cameraPermissionRequestCode = 710
    private var pendingCameraPermissionResult: MethodChannel.Result? = null
    private var cameraWasGrantedBeforeRequest = false

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, accessibilityChannelName)
            .setMethodCallHandler { call, result ->
                try {
                    if (call.method == "openSettings") {
                        startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
                        result.success(null)
                        return@setMethodCallHandler
                    }
                    if (call.method == "isEnabled") {
                        result.success(GestureAccessibilityService.instance != null)
                        return@setMethodCallHandler
                    }
                    if (call.method == "hideCursor") {
                        GestureAccessibilityService.instance?.hideCursor()
                        result.success(null)
                        return@setMethodCallHandler
                    }

                    val service = GestureAccessibilityService.instance
                    if (service == null) {
                        result.error("accessibility_disabled", "Enable Gesture Phone in Accessibility settings.", null)
                        return@setMethodCallHandler
                    }
                    val x = call.argument<Double>("x")?.toFloat() ?: 0.5f
                    val y = call.argument<Double>("y")?.toFloat() ?: 0.5f
                    when (call.method) {
                        "setCursor" -> service.setCursor(x, y).also { result.success(null) }
                        "tapAt" -> result.success(service.tapAt(x, y))
                        "scrollUpAt" -> result.success(service.scrollUpAt(x, y))
                        "scrollDownAt" -> result.success(service.scrollDownAt(x, y))
                        "home" -> result.success(service.goHome())
                        "recents" -> result.success(service.openRecents())
                        else -> result.notImplemented()
                    }
                } catch (error: Exception) {
                    result.error("gesture_action_failed", error.message, null)
                }
            }

        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, cameraChannelName)
            .setMethodCallHandler { call, result ->
                try {
                    when (call.method) {
                        "requestPermission" -> requestCameraPermission(result)
                        "start" -> {
                            if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
                                result.error("camera_permission_denied", "Camera permission is required.", null)
                                return@setMethodCallHandler
                            }
                            val intent = Intent(this, BackgroundCameraService::class.java).apply {
                                action = BackgroundCameraService.ACTION_START
                            }
                            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                                startForegroundService(intent)
                            } else {
                                startService(intent)
                            }
                            result.success(null)
                        }
                        "stop" -> {
                            stopService(Intent(this, BackgroundCameraService::class.java))
                            result.success(null)
                        }
                        "isRunning" -> result.success(BackgroundCameraService.running)
                        else -> result.notImplemented()
                    }
                } catch (error: Exception) {
                    result.error("camera_service_error", error.message, null)
                }
            }

        EventChannel(flutterEngine.dartExecutor.binaryMessenger, cameraFramesChannelName)
            .setStreamHandler(object : EventChannel.StreamHandler {
                override fun onListen(arguments: Any?, events: EventChannel.EventSink?) {
                    CameraFrameEvents.attach(events)
                    if (BackgroundCameraService.cameraReady) {
                        CameraFrameEvents.publish(mapOf("type" to "ready"))
                    }
                }

                override fun onCancel(arguments: Any?) {
                    CameraFrameEvents.attach(null)
                }
            })
    }

    private fun requestCameraPermission(result: MethodChannel.Result) {
        val cameraGranted = checkSelfPermission(Manifest.permission.CAMERA) ==
            PackageManager.PERMISSION_GRANTED
        val requestedPermissions = mutableListOf<String>()
        if (!cameraGranted) requestedPermissions.add(Manifest.permission.CAMERA)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestedPermissions.add(Manifest.permission.POST_NOTIFICATIONS)
        }
        if (requestedPermissions.isEmpty()) {
            result.success(true)
            return
        }
        if (pendingCameraPermissionResult != null) {
            result.error("permission_request_pending", "A camera permission request is already open.", null)
            return
        }
        pendingCameraPermissionResult = result
        cameraWasGrantedBeforeRequest = cameraGranted
        requestPermissions(requestedPermissions.toTypedArray(), cameraPermissionRequestCode)
    }

    @Deprecated("Deprecated in Android")
    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != cameraPermissionRequestCode) return
        val cameraIndex = permissions.indexOf(Manifest.permission.CAMERA)
        val granted = cameraWasGrantedBeforeRequest ||
            cameraIndex >= 0 && grantResults.getOrNull(cameraIndex) == PackageManager.PERMISSION_GRANTED
        pendingCameraPermissionResult?.success(granted)
        pendingCameraPermissionResult = null
        cameraWasGrantedBeforeRequest = false
    }
}
