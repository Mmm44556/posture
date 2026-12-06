// Leak fill (D-26): hides the person's real clothes where they stick out of the virtual garment.
// Same quad as the camera background, drawn after the opaques with ZTest LEqual, so it only
// reaches pixels where nothing of the avatar (garments, depth-only body) is in front of the
// background. There, where the camera sees clothes (label channel 1) close to the avatar (a ring
// of taps on the depth texture finds avatar depth within _RadiusPx), it draws the background
// plate instead of the camera. Far from the avatar nothing changes (tracking errors must not
// erase the person), and without a plate pixel nothing changes either.
Shader "ArmMirror/LeakFill"
{
    Properties
    {
        _Labels ("Labels (person, clothes)", 2D) = "black" {}
        _Plate ("Background Plate", 2D) = "black" {}
        _ClothesMin ("Clothes Probability Threshold", Range(0, 1)) = 0.35
        _RadiusPx ("Search Radius (px)", Float) = 40
        _AvatarDepth ("Avatar Max Eye Depth (m)", Float) = 9
    }
    SubShader
    {
        Tags { "RenderType" = "Transparent" "Queue" = "Transparent-1" "RenderPipeline" = "UniversalPipeline" }
        Pass
        {
            Name "LeakFill"
            ZWrite Off
            ZTest LEqual
            Cull Off
            Blend SrcAlpha OneMinusSrcAlpha

            HLSLPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/DeclareDepthTexture.hlsl"

            TEXTURE2D(_Labels); SAMPLER(sampler_Labels);
            TEXTURE2D(_Plate); SAMPLER(sampler_Plate);
            half _ClothesMin;
            float _RadiusPx, _AvatarDepth;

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
                half clothes = SAMPLE_TEXTURE2D(_Labels, sampler_Labels, i.uv).g;
                if (clothes < _ClothesMin) discard;
                half4 plate = SAMPLE_TEXTURE2D(_Plate, sampler_Plate, i.uv);
                if (plate.a < 0.5) discard;
                float2 suv = GetNormalizedScreenSpaceUV(i.positionCS);
                float2 px = 1.0 / _ScreenParams.xy;
                half near = 0;
                [unroll] for (int k = 0; k < 16; k++)
                {
                    float ang = k * 0.785398 + (k >= 8 ? 0.3927 : 0.0);  // 8 directions, 2 rings
                    float r = _RadiusPx * (k >= 8 ? 1.0 : 0.5);
                    float d = SampleSceneDepth(suv + float2(cos(ang), sin(ang)) * r * px);
                    near = max(near, LinearEyeDepth(d, _ZBufferParams) < _AvatarDepth ? 1.0 : 0.0);
                }
                if (near < 0.5) discard;
                return half4(plate.rgb, saturate((clothes - _ClothesMin) / 0.2));
            }
            ENDHLSL
        }
    }
}
