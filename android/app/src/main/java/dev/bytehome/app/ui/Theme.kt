package dev.bytehome.app.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

// Palette from frontend/style.css: deep navy, cyan light, violet accents.
val Bg = Color(0xFF02040F)
val Bg2 = Color(0xFF081329)
val Bg3 = Color(0xFF102341)
val Fg = Color(0xFFE6F4FA)
val Fg2 = Color(0xFF93AEBD)
val Fg3 = Color(0xFF5F7B8C)
val Cyan = Color(0xFF00DDF9)
val CyanInk = Color(0xFF001519)
val Violet = Color(0xFF9658FF)
val Amber = Color(0xFFFFC24B)
val Mint = Color(0xFF3FE0A8)
val Danger = Color(0xFFFF7A8A)
val Line = Color(0x1F7FD8F0)

/** Categories, chart slices and playlist covers cycle through these. */
val Series = listOf(Cyan, Violet, Amber, Mint, Color(0xFFFF6FB5), Color(0xFF5B8CFF), Color(0xFFFF9454))

val CardShape = RoundedCornerShape(24.dp)
val PillShape = RoundedCornerShape(50)

val Backdrop = Brush.verticalGradient(listOf(Color(0xFF07152E), Bg, Bg))

@Composable
fun ByteTheme(content: @Composable () -> Unit) {
    val base = Typography()
    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = Cyan, onPrimary = CyanInk, secondary = Violet, onSecondary = Fg,
            tertiary = Amber, background = Bg, onBackground = Fg, surface = Bg2, onSurface = Fg,
            surfaceVariant = Bg3, onSurfaceVariant = Fg2, surfaceContainer = Bg2,
            surfaceContainerLow = Bg2, surfaceContainerHigh = Bg3, surfaceContainerHighest = Bg3,
            secondaryContainer = Bg3, onSecondaryContainer = Fg, outline = Fg3, outlineVariant = Line,
            error = Danger,
        ),
        typography = base.copy(
            displayLarge = base.displayLarge.copy(fontWeight = FontWeight.Light, fontSize = 72.sp, letterSpacing = (-2).sp),
            displaySmall = base.displaySmall.copy(fontWeight = FontWeight.Light, letterSpacing = (-1).sp),
            headlineMedium = base.headlineMedium.copy(fontWeight = FontWeight.SemiBold),
            titleLarge = base.titleLarge.copy(fontWeight = FontWeight.SemiBold),
            titleMedium = base.titleMedium.copy(fontWeight = FontWeight.SemiBold),
            labelSmall = TextStyle(fontFamily = FontFamily.Monospace, fontWeight = FontWeight.Medium, fontSize = 11.sp, letterSpacing = 1.6.sp),
        ),
        content = content,
    )
}

/** The base surface: a rounded glass card with a faint edge. Tappable when [onClick] is given. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun Panel(
    modifier: Modifier = Modifier,
    glow: Color? = null,
    padding: Dp = 20.dp,
    onClick: (() -> Unit)? = null,
    onLongClick: (() -> Unit)? = null,
    content: @Composable ColumnScope.() -> Unit,
) {
    val fill = if (glow == null) Brush.verticalGradient(listOf(Bg2, Bg2))
    else Brush.linearGradient(listOf(glow.copy(alpha = 0.20f), Bg2.copy(alpha = 0.95f), Bg2))
    Column(
        modifier
            .fillMaxWidth()
            .clip(CardShape)
            .background(fill)
            .border(BorderStroke(1.dp, (glow ?: Cyan).copy(alpha = if (glow == null) 0.10f else 0.28f)), CardShape)
            .then(if (onClick != null || onLongClick != null) Modifier.combinedClickable(onClick = onClick ?: {}, onLongClick = onLongClick) else Modifier)
            .padding(padding),
        content = content,
    )
}
