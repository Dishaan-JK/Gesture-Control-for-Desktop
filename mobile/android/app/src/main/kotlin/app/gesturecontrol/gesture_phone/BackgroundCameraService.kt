package app.gesturecontrol.gesture_phone

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.graphics.ImageFormat
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.hardware.display.DisplayManager
import android.media.ImageReader
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import android.os.SystemClock
import android.util.Size
import android.view.Display
import android.view.Surface
import io.flutter.plugin.common.EventChannel
import java.nio.ByteBuffer
import kotlin.math.abs

/** Camera capture that remains active while the Flutter activity is backgrounded. */
class BackgroundCameraService : Service() {
    companion object {
        const val ACTION_START = "app.gesturecontrol.gesture_phone.START_CAMERA"
        const val ACTION_STOP = "app.gesturecontrol.gesture_phone.STOP_CAMERA"

        private const val CHANNEL_ID = "gesture_phone_camera"
        private const val NOTIFICATION_ID = 7021
        private const val FRAME_INTERVAL_MS = 100L

        @Volatile
        var running = false
            private set

        @Volatile
        var cameraReady = false
            private set
    }

    private var cameraDevice: CameraDevice? = null
    private var captureSession: CameraCaptureSession? = null
    private var imageReader: ImageReader? = null
    private var cameraThread: HandlerThread? = null
    private var cameraHandler: Handler? = null
    private var lastFrameAtMs = 0L
    private var sensorRotation = 0
    private var autofocusModes = emptySet<Int>()

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopSelf()
            return START_NOT_STICKY
        }
        if (running) return START_NOT_STICKY
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            CameraFrameEvents.publish(mapOf("type" to "error", "message" to "Camera permission is required."))
            stopSelf()
            return START_NOT_STICKY
        }

        startForegroundCameraNotification()
        running = true
        cameraReady = false
        startCameraThread()
        openFrontCamera()
        return START_NOT_STICKY
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        stopSelf()
        super.onTaskRemoved(rootIntent)
    }

    override fun onDestroy() {
        closeCamera()
        running = false
        cameraReady = false
        GestureAccessibilityService.instance?.hideCursor()
        CameraFrameEvents.publish(mapOf("type" to "stopped"))
        stopForeground(STOP_FOREGROUND_REMOVE)
        super.onDestroy()
    }

    private fun startForegroundCameraNotification() {
        val notificationManager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            notificationManager.createNotificationChannel(
                NotificationChannel(
                    CHANNEL_ID,
                    "Gesture tracking",
                    NotificationManager.IMPORTANCE_LOW,
                ).apply {
                    description = "Shows when Gesture Phone is tracking hand gestures."
                },
            )
        }

        val stopIntent = Intent(this, BackgroundCameraService::class.java).apply {
            action = ACTION_STOP
        }
        val stopPendingIntent = PendingIntent.getService(
            this,
            0,
            stopIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notification = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, CHANNEL_ID)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }.setSmallIcon(android.R.drawable.ic_menu_camera)
            .setContentTitle("Gesture Phone is tracking")
            .setContentText("Hand tracking stays active while you use other apps.")
            .setOngoing(true)
            .setCategory(Notification.CATEGORY_SERVICE)
            .addAction(0, "Stop", stopPendingIntent)
            .build()

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(
                NOTIFICATION_ID,
                notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA,
            )
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
    }

    private fun startCameraThread() {
        cameraThread = HandlerThread("GesturePhoneCamera").also { thread ->
            thread.start()
            cameraHandler = Handler(thread.looper)
        }
    }

    private fun openFrontCamera() {
        try {
            val manager = getSystemService(Context.CAMERA_SERVICE) as CameraManager
            val cameraId = manager.cameraIdList.firstOrNull { id ->
                manager.getCameraCharacteristics(id)
                    .get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_FRONT
            } ?: throw IllegalStateException("No front camera is available.")
            val characteristics = manager.getCameraCharacteristics(cameraId)
            sensorRotation = characteristics.get(CameraCharacteristics.SENSOR_ORIENTATION) ?: 0
            autofocusModes = characteristics
                .get(CameraCharacteristics.CONTROL_AF_AVAILABLE_MODES)
                ?.toSet()
                .orEmpty()
            val streamMap = characteristics.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
                ?: throw IllegalStateException("The camera does not support image streaming.")
            val size = streamMap.getOutputSizes(ImageFormat.YUV_420_888)
                ?.minByOrNull { abs(it.width - 640) + abs(it.height - 480) }
                ?: Size(640, 480)
            val reader = ImageReader.newInstance(
                size.width,
                size.height,
                ImageFormat.YUV_420_888,
                2,
            )
            imageReader = reader
            reader.setOnImageAvailableListener(::onImageAvailable, cameraHandler)
            manager.openCamera(cameraId, cameraStateCallback, cameraHandler!!)
        } catch (error: Exception) {
            publishError(error.message ?: "Could not open the front camera.")
            stopSelf()
        }
    }

    private val cameraStateCallback = object : CameraDevice.StateCallback() {
        override fun onOpened(camera: CameraDevice) {
            cameraDevice = camera
            val reader = imageReader ?: return
            try {
                camera.createCaptureSession(
                    listOf(reader.surface),
                    object : CameraCaptureSession.StateCallback() {
                        override fun onConfigured(session: CameraCaptureSession) {
                            if (cameraDevice !== camera) {
                                session.close()
                                return
                            }
                            captureSession = session
                            try {
                                val request = camera.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW).apply {
                                    addTarget(reader.surface)
                                    set(CaptureRequest.CONTROL_MODE, CaptureRequest.CONTROL_MODE_AUTO)
                                    when {
                                        CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_VIDEO in autofocusModes ->
                                            set(
                                                CaptureRequest.CONTROL_AF_MODE,
                                                CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_VIDEO,
                                            )
                                        CaptureRequest.CONTROL_AF_MODE_AUTO in autofocusModes ->
                                            set(
                                                CaptureRequest.CONTROL_AF_MODE,
                                                CaptureRequest.CONTROL_AF_MODE_AUTO,
                                            )
                                    }
                                }.build()
                                session.setRepeatingRequest(request, null, cameraHandler)
                                cameraReady = true
                                CameraFrameEvents.publish(mapOf("type" to "ready"))
                            } catch (error: Exception) {
                                publishError(error.message ?: "Could not start camera capture.")
                                stopSelf()
                            }
                        }

                        override fun onConfigureFailed(session: CameraCaptureSession) {
                            session.close()
                            publishError("The front camera could not start a capture session.")
                            stopSelf()
                        }
                    },
                    cameraHandler,
                )
            } catch (error: Exception) {
                publishError(error.message ?: "Could not configure the front camera.")
                stopSelf()
            }
        }

        override fun onDisconnected(camera: CameraDevice) {
            cameraReady = false
            camera.close()
            if (cameraDevice === camera) cameraDevice = null
            publishError("The front camera disconnected.")
            stopSelf()
        }

        override fun onError(camera: CameraDevice, error: Int) {
            cameraReady = false
            camera.close()
            if (cameraDevice === camera) cameraDevice = null
            publishError("The front camera reported an error ($error).")
            stopSelf()
        }
    }

    private fun onImageAvailable(reader: ImageReader) {
        val image = reader.acquireLatestImage() ?: return
        try {
            val now = SystemClock.elapsedRealtime()
            if (now - lastFrameAtMs < FRAME_INTERVAL_MS) return
            lastFrameAtMs = now
            if (!CameraFrameEvents.hasListener) return

            val planes = image.planes.map { plane ->
                mapOf(
                    "bytes" to plane.buffer.copyBytes(),
                    "bytesPerRow" to plane.rowStride,
                    "bytesPerPixel" to plane.pixelStride,
                )
            }
            CameraFrameEvents.publish(
                mapOf(
                    "type" to "frame",
                    "width" to image.width,
                    "height" to image.height,
                    "rotationDegrees" to imageRotationDegrees(),
                    "timestampMilliseconds" to now,
                    "planes" to planes,
                ),
            )
        } catch (error: Exception) {
            publishError(error.message ?: "Could not read a camera frame.")
        } finally {
            image.close()
        }
    }

    private fun imageRotationDegrees(): Int {
        val display = (getSystemService(Context.DISPLAY_SERVICE) as DisplayManager)
            .getDisplay(Display.DEFAULT_DISPLAY)
        val displayDegrees = when (display?.rotation) {
            Surface.ROTATION_90 -> 90
            Surface.ROTATION_180 -> 180
            Surface.ROTATION_270 -> 270
            else -> 0
        }
        // The selected camera faces the screen. Recompute for every frame so
        // changing the device orientation also updates inference and preview.
        return (sensorRotation - displayDegrees + 360) % 360
    }

    private fun ByteBuffer.copyBytes(): ByteArray {
        val source = duplicate()
        return ByteArray(source.remaining()).also(source::get)
    }

    private fun publishError(message: String) {
        CameraFrameEvents.publish(mapOf("type" to "error", "message" to message))
    }

    private fun closeCamera() {
        cameraHandler?.post {
            runCatching { captureSession?.stopRepeating() }
            runCatching { captureSession?.close() }
            captureSession = null
            runCatching { cameraDevice?.close() }
            cameraDevice = null
            runCatching { imageReader?.setOnImageAvailableListener(null, null) }
            runCatching { imageReader?.close() }
            imageReader = null
        }
        cameraThread?.quitSafely()
        cameraThread = null
        cameraHandler = null
    }
}

/** Delivers only the latest camera data to the Flutter engine on its main thread. */
internal object CameraFrameEvents {
    private val mainHandler = Handler(android.os.Looper.getMainLooper())

    @Volatile
    private var sink: EventChannel.EventSink? = null

    val hasListener: Boolean
        get() = sink != null

    fun attach(eventSink: EventChannel.EventSink?) {
        sink = eventSink
    }

    fun publish(event: Map<String, Any?>) {
        mainHandler.post { sink?.success(event) }
    }
}
