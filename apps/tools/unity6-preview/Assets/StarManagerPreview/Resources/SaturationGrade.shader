Shader "StarManager/SaturationGrade"
{
    Properties
    {
        _MainTex ("Texture", 2D) = "white" {}
        _Saturation ("Saturation", Float) = 1
        _Exposure ("Exposure", Float) = 1
        _Contrast ("Contrast", Float) = 1
    }
    SubShader
    {
        Cull Off
        ZWrite Off
        ZTest Always
        Blend SrcAlpha OneMinusSrcAlpha

        Pass
        {
            CGPROGRAM
            #pragma vertex vert_img
            #pragma fragment frag
            #include "UnityCG.cginc"

            sampler2D _MainTex;
            float _Saturation;
            float _Exposure;
            float _Contrast;

            float4 frag (v2f_img i) : SV_Target
            {
                float4 color = tex2D(_MainTex, i.uv);
                // 曝光：按倍率整体抬/压，先于对比度作用。
                color.rgb = saturate(color.rgb * _Exposure);
                // 对比度：围绕 0.5 拉开或收拢明暗。
                color.rgb = saturate((color.rgb - 0.5) * _Contrast + 0.5);
                float luminance = dot(color.rgb, float3(0.299, 0.587, 0.114));
                color.rgb = lerp(float3(luminance, luminance, luminance), color.rgb, _Saturation);
                return color;
            }
            ENDCG
        }
    }
    Fallback Off
}
