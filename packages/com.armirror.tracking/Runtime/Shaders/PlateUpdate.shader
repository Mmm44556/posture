// Background plate (D-26): an exponential average of the camera frame over the pixels where
// no person is (label plane channel 0, dilated over 3x3 label texels). Alpha = 1 once a pixel
// has been seen empty at least once. Drawn with Graphics.Blit into the next ping-pong target;
// _MainTex = new camera frame, _Prev = the plate so far.
Shader "Hidden/ArmMirror/PlateUpdate"
{
    Properties
    {
        _MainTex ("Camera Frame", 2D) = "black" {}
        _Prev ("Previous Plate", 2D) = "black" {}
        _Labels ("Labels (person, clothes)", 2D) = "white" {}
        _Rate ("Update Rate", Range(0, 1)) = 0.1
        _PersonMax ("Person Probability Treated As Empty", Range(0, 1)) = 0.1
    }
    SubShader
    {
        Tags { "RenderPipeline" = "UniversalPipeline" }
        Pass
        {
            ZWrite Off ZTest Always Cull Off
            HLSLPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"

            TEXTURE2D(_MainTex); SAMPLER(sampler_MainTex);
            TEXTURE2D(_Prev); SAMPLER(sampler_Prev);
            TEXTURE2D(_Labels); SAMPLER(sampler_Labels);
            float4 _Labels_TexelSize;
            half _Rate, _PersonMax;

            struct Attributes { float4 positionOS : POSITION; float2 uv : TEXCOORD0; };
            struct Varyings { float4 positionCS : SV_POSITION; float2 uv : TEXCOORD0; };

            Varyings vert(Attributes v)
            {
                Varyings o;
                // Graphics.Blit's quad spans 0..1; URP's view-projection is not set outside a camera
                o.positionCS = float4(v.positionOS.xy * 2.0 - 1.0, 0.5, 1.0);
                #if UNITY_UV_STARTS_AT_TOP
                o.positionCS.y = -o.positionCS.y;
                #endif
                o.uv = v.uv;
                return o;
            }

            half4 frag(Varyings i) : SV_Target
            {
                half person = 0;
                [unroll] for (int y = -1; y <= 1; y++)
                [unroll] for (int x = -1; x <= 1; x++)
                    person = max(person, SAMPLE_TEXTURE2D(_Labels, sampler_Labels, i.uv + float2(x, y) * _Labels_TexelSize.xy * 1.5).r);
                half4 prev = SAMPLE_TEXTURE2D(_Prev, sampler_Prev, i.uv);
                half3 cam = SAMPLE_TEXTURE2D(_MainTex, sampler_MainTex, i.uv).rgb;
                half w = person <= _PersonMax ? (prev.a < 0.5 ? 1.0 : _Rate) : 0.0;
                return half4(lerp(prev.rgb, cam, w), max(prev.a, w > 0 ? 1.0 : 0.0));
            }
            ENDHLSL
        }
    }
}
