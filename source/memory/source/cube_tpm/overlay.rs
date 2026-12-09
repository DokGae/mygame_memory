//! Python lifecycle bridge for the embedded minimap overlay, never a helper process.
use pyo3::prelude::*;

#[pyclass]
pub struct CubeOverlay {
    session: monitor_cube_overlay::Session,
}

#[pymethods]
impl CubeOverlay {
    #[new]
    #[pyo3(signature = (directory, catalogue, show=true))]
    fn new(directory: String, catalogue: String, show: bool) -> PyResult<Self> {
        let catalogue = serde_json::from_str(&catalogue).map_err(|e| pyo3::exceptions::PyValueError::new_err(e.to_string()))?;
        Ok(Self {
            session: monitor_cube_overlay::Session::start_with_catalogue(directory.into(), show, Some(catalogue)),
        })
    }
    fn open(&self) {
        self.session.show();
    }
    fn pause(&self, paused: bool) {
        self.session.pause(paused);
    }
    fn is_running(&self) -> bool {
        self.session.running()
    }
    fn snapshot(&self) -> String {
        self.session.snapshot()
    }
    fn close(&mut self, py: Python<'_>) {
        py.detach(|| self.session.close());
    }
}
