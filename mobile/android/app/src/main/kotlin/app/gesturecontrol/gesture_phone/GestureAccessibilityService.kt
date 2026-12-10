package app.gesturecontrol.gesture_phone

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PixelFormat
import android.util.DisplayMetrics
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import kotlin.math.roundToInt

class GestureAccessibilityService : AccessibilityService() {
    companion object {
        @Volatile
        var instance: GestureAccessibilityService? = null
            private set
    }

    private val mainHandler = Handler(Looper.getMainLooper())
    private var windowManager: WindowManager? = null
    private var cursorView: CursorView? = null
    private var cursorParams: WindowManager.LayoutParams? = null

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
        windowManager = getSystemService(WINDOW_SERVICE) as WindowManager
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) = Unit

    override fun onInterrupt() = Unit

    override fun onUnbind(intent: android.content.Intent?): Boolean {
        hideCursor()
        if (instance === this) instance = null
        return super.onUnbind(intent)
    }

    override fun onDestroy() {
        hideCursor()
        if (instance === this) instance = null
        super.onDestroy()
    }

    fun setCursor(normalizedX: Float, normalizedY: Float) {
        mainHandler.post {
            val manager = windowManager ?: return@post
            val size = dp(28)
            val view = cursorView ?: CursorView(this).also { cursor ->
                val params = WindowManager.LayoutParams(
                    size,
                    size,
                    WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                    WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                        WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE or
                        WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
                    PixelFormat.TRANSLUCENT,
                ).apply {
                    gravity = Gravity.TOP or Gravity.START
                }
                cursorView = cursor
                cursorParams = params
                manager.addView(cursor, params)
            }
            val params = cursorParams ?: return@post
            val metrics = displayMetrics()
            params.x = (normalizedX.coerceIn(0f, 1f) * metrics.widthPixels - size / 2f).roundToInt()
            params.y = (normalizedY.coerceIn(0f, 1f) * metrics.heightPixels - size / 2f).roundToInt()
            runCatching { manager.updateViewLayout(view, params) }
        }
    }

    fun hideCursor() {
        mainHandler.post {
            val view = cursorView ?: return@post
            runCatching { windowManager?.removeView(view) }
            cursorView = null
            cursorParams = null
        }
    }

    fun tapAt(x: Float, y: Float): Boolean = dispatchStroke(listOf(point(x, y)), 55L)

    fun scrollDownAt(x: Float, y: Float): Boolean = dispatchStroke(
        listOf(point(x, y), point(x, y - 0.22f)),
        420L,
    )

    fun scrollUpAt(x: Float, y: Float): Boolean = dispatchStroke(
        listOf(point(x, y), point(x, y + 0.22f)),
        420L,
    )

    fun goHome(): Boolean = performGlobalAction(GLOBAL_ACTION_HOME)

    fun openRecents(): Boolean = performGlobalAction(GLOBAL_ACTION_RECENTS)

    private fun dispatchStroke(points: List<ScreenPoint>, durationMs: Long): Boolean {
        val path = Path().apply {
            moveTo(points.first().x, points.first().y)
            if (points.size == 1) {
                val metrics = displayMetrics()
                val endX = if (points.first().x < metrics.widthPixels - 1) {
                    points.first().x + 1f
                } else {
                    points.first().x - 1f
                }
                lineTo(endX, points.first().y)
            } else {
                points.drop(1).forEach { lineTo(it.x, it.y) }
            }
        }
        val gesture = GestureDescription.Builder()
            .addStroke(GestureDescription.StrokeDescription(path, 0L, durationMs))
            .build()
        return dispatchGesture(gesture, null, mainHandler)
    }

    private fun point(normalizedX: Float, normalizedY: Float): ScreenPoint {
        val metrics = displayMetrics()
        return ScreenPoint(
            normalizedX.coerceIn(0f, 1f) * (metrics.widthPixels - 1),
            normalizedY.coerceIn(0f, 1f) * (metrics.heightPixels - 1),
        )
    }

    @Suppress("DEPRECATION")
    private fun displayMetrics(): DisplayMetrics = DisplayMetrics().also { metrics ->
        windowManager?.defaultDisplay?.getRealMetrics(metrics)
            ?: run { metrics.setTo(resources.displayMetrics) }
    }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).roundToInt()

    private data class ScreenPoint(val x: Float, val y: Float)

    private class CursorView(context: android.content.Context) : View(context) {
        private val outline = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeWidth = 2.5f * resources.displayMetrics.density
            color = Color.rgb(128, 242, 207)
        }
        private val center = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.FILL
            color = Color.rgb(128, 242, 207)
        }

        override fun onDraw(canvas: Canvas) {
            super.onDraw(canvas)
            val radius = width / 2f - outline.strokeWidth
            canvas.drawCircle(width / 2f, height / 2f, radius, outline)
            canvas.drawCircle(width / 2f, height / 2f, 2.5f * resources.displayMetrics.density, center)
        }
    }
}
