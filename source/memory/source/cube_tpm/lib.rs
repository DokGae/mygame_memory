mod overlay;
use pyo3::prelude::*;
#[pymodule]
fn _cube_tpm(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("MEMORY_API", 1u32)?;
    m.add("EMBEDDED_MEMORY", cfg!(feature = "embedded-memory"))?;
    m.add_class::<overlay::CubeOverlay>()?;
    Ok(())
}
