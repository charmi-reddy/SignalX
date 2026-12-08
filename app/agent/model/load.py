from strands.models.bedrock import BedrockModel

def load_model():
    return BedrockModel(
        model_id="amazon.nova-lite-v1:0",
        region_name="ap-southeast-2",
    )
