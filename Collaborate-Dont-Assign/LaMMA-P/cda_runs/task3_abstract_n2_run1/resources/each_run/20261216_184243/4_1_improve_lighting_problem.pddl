(define (problem improve_lighting_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    lightSwitch - object
    bedroom - object
  )
  (:init
    (at robot2 bedroom)
    (at-location lightSwitch bedroom)
    (inaction robot2)
  )
  (:goal
    (and
      (switch-on robot2 lightSwitch)
    )
  )
)