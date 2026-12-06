// Body occluder (M5): writes depth only, before the garments, so garment parts behind or
// inside the body are hidden while the camera image (the real person) shows through.
// _Inset pulls the surface inwards along its normals (metres), so skin-tight clothes are not
// lost to depth ties with the body they were modelled on (D-25).
Shader "ArmMirror/DepthOnly"
{
    Properties
    {
        _Inset ("Inset (m)", Float) = 0
    }
    SubShader
    {
        Tags { "RenderType" = "Opaque" "Queue" = "Geometry-10" "RenderPipeline" = "UniversalPipeline" }
        Pass
        {
            Name "DepthOnlyOccluder"
            ColorMask 0
            ZWrite On
            ZTest LEqual
            Cull Back

            HLSLPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"

            CBUFFER_START(UnityPerMaterial)
            float _Inset;
            CBUFFER_END

            struct Attributes { float4 positionOS : POSITION; float3 normalOS : NORMAL; };
            struct Varyings { float4 positionCS : SV_POSITION; };

            Varyings vert(Attributes v)
            {
                Varyings o;
                float3 ws = TransformObjectToWorld(v.positionOS.xyz) - TransformObjectToWorldNormal(v.normalOS) * _Inset;
                o.positionCS = TransformWorldToHClip(ws);
                return o;
            }

            half4 frag(Varyings i) : SV_Target { return 0; }
            ENDHLSL
        }
    }
}
