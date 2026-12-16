(define (problem dim_lights_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    lightSwitch - object
    bedroom - object
  )
  (:init
    (at robot2 bedroom)
    (inaction robot2)
  )
  (:goal
    (and
      (switch-off robot2 lightSwitch)
    )
  )
)