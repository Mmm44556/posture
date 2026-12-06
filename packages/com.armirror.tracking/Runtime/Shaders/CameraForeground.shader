// Foreground occluders (M5): the camera frame again, drawn last over everything with the
// occluder mask (hair, face, hands; frame alpha) as opacity. Same quad geometry as the
// background, so it is pixel-aligned: out = camera * fg + scene * (1 - fg), which is the
// Python compositor's camera*(1-a') + garment*a' with a' = a_garment * (1 - fg).
Shader "ArmMirror/CameraForeground"
{
    Properties
    {
        _MainTex ("Camera Frame (alpha = occluder mask)", 2D) = "black" {}
        _Strength ("Occlusion Strength", Range(0, 1)) = 1
    }
    SubShader
    {
        Tags { "RenderType" = "Transparent" "Queue" = "Overlay" "RenderPipeline" = "UniversalPipeline" }
        Pass
        {
            Name "CameraForeground"
            ZWrite Off
            ZTest Always
            Cull Off
            Blend SrcAlpha OneMinusSrcAlpha

            HLSLPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"

            TEXTURE2D(_MainTex);
            SAMPLER(sampler_MainTex);
            half _Strength;

            struct Attributes { float4 positionOS : POSITION; float2 uv : TEXCOORD0; };
            struct Varyings { float4 positionCS : SV_POSITION; float2 uv : TEXCOORD0; };

            Varyings vert(Attributes v)
            {
                Varyings o;
                o.positionCS = TransformObjectToHClip(v.positionOS.xyz);
                o.uv = v.uv;
                return o;
            }

            half4 frag(Varyings i) : SV_Target
            {
                half4 c = SAMPLE_TEXTURE2D(_MainTex, sampler_MainTex, i.uv);
                return half4(c.rgb, c.a * _Strength);  // alpha is linear in sRGB textures
            }
            ENDHLSL
        }
    }
}
