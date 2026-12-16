(define (problem set_exercise_equipment_problem)
  (:domain robot6)
  (:objects
    robot6 - robot
    exercise_equipment - object
    bedroom - object
    workout_area - object
  )
  (:init
    (at robot6 bedroom)
    (at-location exercise_equipment bedroom)
    (inaction robot6)
  )
  (:goal
    (and
      (at-location exercise_equipment workout_area)
    )
  )
)